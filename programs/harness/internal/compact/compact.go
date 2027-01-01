// Package compact 实现五层上下文压缩管线。
// 顺序固定为「先便宜后昂贵」：L1 预算削减 → L2 时间纵深裁剪 → L3 微压缩
// → L4 折叠 → L5 语义压缩兜底。任何一层够用就不再往下一层走。
package compact

import (
	"fmt"
	"strings"
)

type Role string

const (
	RoleSystem      Role = "system"
	RoleUser        Role = "user"
	RoleAssistant   Role = "assistant"
	RoleObservation Role = "observation"
)

const (
	KindDecision    = "decision"    // 模型做出的结论/承诺，压缩时必须保住
	KindObservation = "observation" // 工具返回，可裁剪
	KindPlan        = "plan"
	KindMemory      = "memory"
	KindTodo        = "todo"
	KindText        = "text"
	KindSummary     = "summary"
)

type Msg struct {
	ID         string `json:"id"`
	Role       Role   `json:"role"`
	Kind       string `json:"kind"`
	Content    string `json:"content"`
	Tokens     int    `json:"tokens"`
	Turn       int    `json:"turn"`
	Pinned     bool   `json:"pinned"`
	ArtifactID string `json:"artifact_id,omitempty"`
	Referenced bool   `json:"referenced,omitempty"`
}

// EstTokens 是确定性的粗估：4 rune ≈ 1 token。真实计价由 provider 回填，
// 这里只需要"同一输入永远得到同一数字"，方便断言。
func EstTokens(s string) int {
	n := len([]rune(s))
	return n/4 + 1
}

func (m Msg) est() int {
	if m.Tokens > 0 {
		return m.Tokens
	}
	return EstTokens(m.Content) + 2
}

func Total(msgs []Msg) int {
	sum := 0
	for _, m := range msgs {
		sum += m.est()
	}
	return sum
}

type Options struct {
	MaxToolOutputTokens int // L1：单条观测的上限
	SnipAfterTurns      int // L2：超过多少轮的老观测可以裁掉
	CollapseAtTokens    int // L4：到多少 token 开始折叠
	WindowLimitTokens   int // L5：硬窗口
	MicroMinRunTokens   int // L3：小于该值的相邻同类消息可合并
	MicroMinAgeTurns    int // L3：只动足够老的消息，避免打穿前缀
	TailKeep            int // L5：末尾必须原样保留的条数
}

func DefaultOptions() Options {
	return Options{
		MaxToolOutputTokens: 400,
		SnipAfterTurns:      8,
		CollapseAtTokens:    6000,
		WindowLimitTokens:   12000,
		MicroMinRunTokens:   40,
		MicroMinAgeTurns:    5,
		TailKeep:            6,
	}
}

type Result struct {
	Messages       []Msg    `json:"messages"`
	Layers         []string `json:"layers"`
	TokensBefore   int      `json:"tokens_before"`
	TokensAfter    int      `json:"tokens_after"`
	Reinjected     []string `json:"reinjected"`
	PrefixHitRatio float64  `json:"prefix_hit_ratio"`
}

// Pipeline 有状态：它记住上一次真正发给模型的序列，用来算缓存前缀命中率。
type Pipeline struct {
	opt  Options
	last []Msg
}

func NewPipeline(o Options) *Pipeline { return &Pipeline{opt: o} }

func (p *Pipeline) Options() Options { return p.opt }

// Apply 在每次模型调用前跑一遍。plan/memory/todo 是"压缩后必须复活"的三件东西。
func (p *Pipeline) Apply(msgs []Msg, turn int, plan, memory, todo string) Result {
	res := Result{TokensBefore: Total(msgs), PrefixHitRatio: p.hit(msgs)}
	cur := clone(msgs)

	// L1 预算削减：单条观测超限就地截断，原文由 artifact 保管。
	if p.opt.MaxToolOutputTokens > 0 {
		changed := false
		for i, m := range cur {
			if m.Kind == KindObservation && m.est() > p.opt.MaxToolOutputTokens {
				cur[i] = truncate(m, p.opt.MaxToolOutputTokens)
				changed = true
			}
		}
		if changed {
			res.Layers = append(res.Layers, "L1_budget")
		}
	}

	// L2 时间纵深裁剪：老的、没被引用的观测换成一行占位。
	if p.opt.SnipAfterTurns > 0 {
		changed := false
		for i, m := range cur {
			if m.Kind != KindObservation || m.Pinned || m.Referenced {
				continue
			}
			if turn-m.Turn > p.opt.SnipAfterTurns {
				cur[i] = Msg{
					ID: m.ID, Role: m.Role, Kind: KindSummary, Turn: m.Turn,
					ArtifactID: m.ArtifactID,
					Content:    fmt.Sprintf("[观测已裁剪 t=%d%s]", m.Turn, artifactSuffix(m.ArtifactID)),
				}
				changed = true
			}
		}
		if changed {
			res.Layers = append(res.Layers, "L2_snip")
		}
	}

	// L3 微压缩：合并够老、够小的相邻同类消息。
	// 只在上下文已有压力时才动它——没压力就合并等于白打穿 prompt 前缀。
	if p.opt.MicroMinRunTokens > 0 && p.opt.CollapseAtTokens > 0 && Total(cur) > p.opt.CollapseAtTokens/2 {
		merged, changed := microMerge(cur, turn, p.opt)
		cur = merged
		if changed {
			res.Layers = append(res.Layers, "L3_micro")
		}
	}

	// L4 折叠：按轮次分桶折叠成阶段摘要，决定（decision）逐条保留。
	if p.opt.CollapseAtTokens > 0 && Total(cur) > p.opt.CollapseAtTokens {
		folded, changed := collapse(cur)
		cur = folded
		if changed {
			res.Layers = append(res.Layers, "L4_collapse")
		}
	}

	// L5 语义压缩兜底：保 system + pinned + 末尾，其余压成一条全局摘要。
	if p.opt.WindowLimitTokens > 0 && Total(cur) > p.opt.WindowLimitTokens {
		cur = windowFold(cur, p.opt.TailKeep)
		res.Layers = append(res.Layers, "L5_window")
	}

	// 压缩后复活三件：计划、记忆、当前 todo。缺一件，模型就会"忘了为什么在这"。
	cur, reinjected := reinject(cur, plan, memory, todo)
	res.Reinjected = reinjected

	res.Messages = cur
	res.TokensAfter = Total(cur)
	p.last = clone(cur)
	return res
}

// hit 计算与上一次发送序列的公共前缀占比——prompt cache 是否被打穿的直接指标。
func (p *Pipeline) hit(msgs []Msg) float64 {
	if len(p.last) == 0 {
		return 0
	}
	matched := 0
	for i := 0; i < len(msgs) && i < len(p.last); i++ {
		if msgs[i].ID != p.last[i].ID {
			break
		}
		matched += msgs[i].est()
	}
	denom := 0
	for _, m := range p.last {
		denom += m.est()
	}
	if denom == 0 || matched == 0 {
		return 0
	}
	r := float64(matched) / float64(denom)
	if r > 1 {
		r = 1
	}
	return r
}

func artifactSuffix(id string) string {
	if id == "" {
		return ""
	}
	return " artifact=" + id
}

func truncate(m Msg, limit int) Msg {
	budget := limit * 4
	head := budget * 2 / 3
	tail := budget - head
	r := []rune(m.Content)
	if len(r) <= budget {
		return m
	}
	omitted := len(r) - budget
	art := m.ArtifactID
	if art == "" {
		art = m.ID
	}
	m.Content = string(r[:head]) +
		fmt.Sprintf("…[中段省略 %d 字符，原文 artifact=%s]…", omitted, art) +
		string(r[len(r)-tail:])
	m.Tokens = 0
	m.ArtifactID = art
	return m
}

func microMerge(msgs []Msg, turn int, opt Options) ([]Msg, bool) {
	out := make([]Msg, 0, len(msgs))
	changed := false
	for _, m := range msgs {
		if n := len(out); n > 0 {
			prev := &out[n-1]
			mergeable := !m.Pinned && !prev.Pinned &&
				prev.Role == m.Role && prev.Kind == m.Kind &&
				prev.est() < opt.MicroMinRunTokens && m.est() < opt.MicroMinRunTokens &&
				turn-m.Turn > opt.MicroMinAgeTurns && turn-prev.Turn > opt.MicroMinAgeTurns
			if mergeable {
				prev.Content = prev.Content + "\n" + m.Content
				prev.Tokens = 0
				changed = true
				continue
			}
		}
		out = append(out, m)
	}
	return out, changed
}

func collapse(msgs []Msg) ([]Msg, bool) {
	if len(msgs) < 8 {
		return msgs, false
	}
	// 只折叠前 60%，末 40% 原样保留（模型正在用的上下文别动）。
	cut := len(msgs) * 6 / 10
	head, tail := msgs[:cut], msgs[cut:]

	buckets := map[int][]Msg{}
	order := []int{}
	for _, m := range head {
		b := m.Turn / 4
		if _, ok := buckets[b]; !ok {
			order = append(order, b)
		}
		buckets[b] = append(buckets[b], m)
	}

	out := make([]Msg, 0, len(msgs))
	for _, b := range order {
		group := buckets[b]
		var decisions, others []string
		var carried []Msg // 之前已经折叠过的摘要必须原样带下去，不能二次折叠时被吞掉
		pinned := false
		from, to := group[0].Turn, group[0].Turn
		for _, m := range group {
			if m.Pinned {
				pinned = true
				out = append(out, m) // pinned 原样带过来
				continue
			}
			if m.Turn < from {
				from = m.Turn
			}
			if m.Turn > to {
				to = m.Turn
			}
			switch m.Kind {
			case KindDecision:
				decisions = append(decisions, clip(m.Content, 200))
			case KindSummary:
				carried = append(carried, m)
			default:
				others = append(others, clip(m.Content, 60))
			}
		}
		// 已有摘要必须无条件带下去：否则二次折叠会把上一轮折叠出的"决定"静默吃掉
		out = append(out, carried...)
		if len(decisions) == 0 && len(others) == 0 {
			continue
		}
		var sb strings.Builder
		fmt.Fprintf(&sb, "[阶段摘要 t=%d..%d]", from, to)
		if len(decisions) > 0 {
			sb.WriteString(" 决定：")
			sb.WriteString(strings.Join(dedupe(decisions), " | "))
		}
		if len(others) > 0 {
			sb.WriteString(" 经过：")
			sb.WriteString(strings.Join(dedupe(others), " | "))
		}
		if pinned {
			sb.WriteString(" （含保留项，见下）")
		}
		out = append(out, Msg{
			ID:      fmt.Sprintf("sum-b%d", b),
			Role:    RoleAssistant,
			Kind:    KindSummary,
			Content: sb.String(),
			Turn:    from,
		})
	}
	out = append(out, tail...)
	return out, true
}

func windowFold(msgs []Msg, tailKeep int) []Msg {
	out := make([]Msg, 0, tailKeep+4)
	var kept []Msg
	var dropped []Msg
	for _, m := range msgs {
		if m.Pinned || m.Role == RoleSystem || m.Kind == KindSummary {
			kept = append(kept, m)
		} else {
			dropped = append(dropped, m)
		}
	}
	// 末尾若干条原样保留
	if tailKeep > 0 && len(dropped) > tailKeep {
		cut := len(dropped) - tailKeep
		kept = append(kept, Msg{
			ID:      "win-fold",
			Role:    RoleAssistant,
			Kind:    KindSummary,
			Content: fmt.Sprintf("[窗口压缩：%d 条较早消息已折叠，保留末尾 %d 条]", cut, tailKeep),
		})
		kept = append(kept, dropped[cut:]...)
	} else {
		kept = append(kept, dropped...)
	}
	out = append(out, kept...)
	return out
}

func reinject(msgs []Msg, plan, memory, todo string) ([]Msg, []string) {
	var injected []string
	add := func(kind, content string) {
		for i, m := range msgs {
			if m.Kind == kind {
				if m.Content != content {
					msgs[i].Content = content
					msgs[i].Tokens = 0
					injected = append(injected, kind)
				}
				return
			}
		}
		msgs = append(msgs, Msg{
			ID:      "pin-" + kind,
			Role:    RoleSystem,
			Kind:    kind,
			Content: content,
			Pinned:  true,
			Turn:    -1,
		})
		injected = append(injected, kind)
	}
	if strings.TrimSpace(plan) != "" {
		add(KindPlan, "当前计划：\n"+plan)
	}
	if strings.TrimSpace(memory) != "" {
		add(KindMemory, "长期记忆：\n"+memory)
	}
	if strings.TrimSpace(todo) != "" {
		add(KindTodo, "任务状态：\n"+todo)
	}
	return msgs, injected
}

func clip(s string, n int) string {
	r := []rune(strings.TrimSpace(s))
	if len(r) <= n {
		return string(r)
	}
	return string(r[:n]) + "…"
}

func dedupe(in []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(in))
	for _, s := range in {
		if s == "" || seen[s] {
			continue
		}
		seen[s] = true
		out = append(out, s)
	}
	return out
}

func clone(msgs []Msg) []Msg {
	out := make([]Msg, len(msgs))
	copy(out, msgs)
	return out
}
