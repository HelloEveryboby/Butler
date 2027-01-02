package acceptance

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"butler.dev/harness/internal/budget"
	"butler.dev/harness/internal/compact"
	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/loop"
	"butler.dev/harness/internal/plan"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/session"
	"butler.dev/harness/internal/tool"
)

type rig struct {
	t     *testing.T
	dir   string
	store *session.Store
	bus   *event.Bus
	gate  *policy.Gate
	reg   *tool.Registry
	plans *plan.Store
}

func newRig(t *testing.T, userRules []policy.Rule) *rig {
	t.Helper()
	dir := t.TempDir()
	st, err := session.Open(dir)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	reg := tool.NewRegistry(tool.NewArtifactStore(filepath.Join(dir, "artifacts")))
	for _, tl := range tool.Builtins(dir) {
		reg.Register(tl)
	}
	return &rig{
		t: t, dir: dir, store: st, bus: event.NewBus(),
		gate: policy.NewGate(nil, userRules), reg: reg,
		plans: plan.NewStore(filepath.Join(dir, "plans")),
	}
}

// registerBigTool 注册一个会产出大段观测的工具：真实长任务的压力来自"工具输出很大"，
// 而不是靠把阈值调小来假装压力。
func (r *rig) registerBigTool() {
	r.reg.Register(tool.Tool{
		Name: "log.tail", Description: "读取日志尾部", Risk: policy.R0, Idempotent: true,
		MaxOutputBytes: 1 << 20, InputSchema: "path:string",
		Run: func(_ context.Context, _ map[string]any) (map[string]any, []string, error) {
			return map[string]any{
				"path":    "app.log",
				"content": strings.Repeat("2027-01-02 INFO heartbeat ok\n", 120),
			}, nil, nil
		},
	})
}

func (r *rig) loop(cfg loop.Config) *loop.Loop {
	return loop.New(cfg, r.store, r.bus, r.gate, r.reg, r.plans)
}

type fnModel struct {
	name        string
	fn          func(loop.Request) loop.Action
	witnessText string
	witness     []int
	calls       int
}

func (m *fnModel) Name() string { return m.name }

func (m *fnModel) Next(_ context.Context, req loop.Request) (loop.Action, error) {
	m.calls++
	if m.witnessText != "" {
		for _, msg := range req.Messages {
			if strings.Contains(msg.Content, m.witnessText) {
				m.witness = append(m.witness, req.Turn)
				break
			}
		}
	}
	return m.fn(req), nil
}

type yesApprover struct{ asked []policy.Confirm }

func (a *yesApprover) Ask(_ context.Context, c policy.Confirm) (bool, error) {
	a.asked = append(a.asked, c)
	return true, nil
}

func collect(t *testing.T, ch <-chan event.Event) []event.Event {
	t.Helper()
	var out []event.Event
	deadline := time.After(3 * time.Second)
	for {
		select {
		case e, ok := <-ch:
			if !ok {
				return out
			}
			out = append(out, e)
			if e.Kind == event.RunFinished {
				return out
			}
		case <-deadline:
			t.Fatalf("等待事件超时，已收到 %d 条", len(out))
		}
	}
}

func kinds(evs []event.Event) map[event.Kind]int {
	m := map[event.Kind]int{}
	for _, e := range evs {
		m[e.Kind]++
	}
	return m
}

// 闸门 1：同一 run 必须能被多个表面同时订阅，且逐条一致。
func TestTwoSubscribersSeeIdenticalStream(t *testing.T) {
	r := newRig(t, nil)
	if err := os.WriteFile(filepath.Join(r.dir, "a.txt"), []byte("hello butler"), 0o644); err != nil {
		t.Fatal(err)
	}
	ch1, c1 := r.bus.Subscribe(512)
	defer c1()
	ch2, c2 := r.bus.Subscribe(512)
	defer c2()

	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		if req.Turn < 2 {
			return loop.Action{
				Text: "先看一眼文件",
				Tool: &loop.ToolCall{Name: "fs.read", Args: map[string]any{"path": "a.txt"}},
			}
		}
		return loop.Action{Text: "内容是 hello butler"}
	}}

	out, err := r.loop(loop.Config{}).Run(context.Background(), "run-stream", "tui:main", "读一下 a.txt", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}

	e1 := collect(t, ch1)
	e2 := collect(t, ch2)
	if len(e1) != len(e2) {
		t.Fatalf("两个订阅者事件数不同: %d vs %d", len(e1), len(e2))
	}
	for i := range e1 {
		if e1[i].Hash != e2[i].Hash || e1[i].Kind != e2[i].Kind {
			t.Fatalf("第 %d 条事件不一致: %s/%s vs %s/%s", i, e1[i].Kind, e1[i].Hash[:8], e2[i].Kind, e2[i].Hash[:8])
		}
	}
	if e1[len(e1)-1].Kind != event.RunFinished {
		t.Fatal("事件流必须以 run_finished 收尾")
	}
}

// 闸门 2：崩溃恢复不重放已完成 step，飞行中的 step 标 interrupted，会话授权不继承。
func TestResumeDoesNotReplayCompletedSteps(t *testing.T) {
	r := newRig(t, nil)
	runID := "run-crash"
	appendEv := func(stepID string, k event.Kind, payload any) {
		t.Helper()
		if _, err := r.store.Append(runID, "tui:main", event.Event{
			StepID: stepID, Kind: k, Payload: event.MustPayload(payload),
		}); err != nil {
			t.Fatalf("append %s: %v", k, err)
		}
	}
	appendEv("", event.RunStarted, map[string]any{"session_key": "tui:main", "prompt": "继续昨天的清单"})
	appendEv("s0001", event.StepStarted, map[string]any{"step": 1})
	appendEv("s0001", event.ModelRequest, map[string]any{"tokens": 120})
	appendEv("s0001", event.ModelResponse, map[string]any{"tool": "fs.read", "text": ""})
	appendEv("s0001", event.ToolProposed, map[string]any{"tool": "fs.read"})
	appendEv("s0001", event.ToolResult, map[string]any{"tool": "fs.read", "ok": true, "summary": "a.txt → 内容", "writes": []string{}})
	appendEv("s0002", event.StepStarted, map[string]any{"step": 2})
	appendEv("s0002", event.ModelRequest, map[string]any{"tokens": 140})
	// 进程在此刻被 kill：s0002 处于飞行中

	r.gate.GrantSession(policy.Call{Tool: "fs.write", Risk: policy.R2, Target: "old.md"})

	model := &fnModel{name: "fake", fn: func(loop.Request) loop.Action { return loop.Action{Text: "从第 2 步续上了"} }}
	out, err := r.loop(loop.Config{}).Resume(context.Background(), runID, model, nil)
	if err != nil {
		t.Fatalf("resume: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}
	if r.gate.SessionGrants() != 0 {
		t.Fatalf("resume 不得继承会话授权，仍有 %d 条", r.gate.SessionGrants())
	}

	evs, err := r.store.Load(runID)
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	steps := map[string]int{}
	interrupted := 0
	for _, e := range evs {
		if e.Kind == event.StepStarted {
			steps[e.StepID]++
		}
		if e.Kind == event.StepInterrupted && e.StepID == "s0002" {
			interrupted++
		}
	}
	if steps["s0001"] != 1 {
		t.Fatalf("已完成的 s0001 被重放了 %d 次", steps["s0001"])
	}
	if steps["s0002"] != 1 {
		t.Fatalf("飞行中的 s0002 不应重跑，出现 %d 次", steps["s0002"])
	}
	if interrupted != 1 {
		t.Fatalf("飞行中的 step 必须标 interrupted，实际 %d 次", interrupted)
	}
	k := kinds(evs)
	if k[event.RunResumed] != 1 || k[event.RunFinished] != 1 {
		t.Fatalf("应各有一条 run_resumed / run_finished，实际 %v", k)
	}
	// 工具只执行过一次：整条轨迹里 fs.read 的 tool_result 只有 1 条
	toolResults := 0
	for _, e := range evs {
		if e.Kind == event.ToolResult {
			toolResults++
		}
	}
	if toolResults != 1 {
		t.Fatalf("工具结果应只有 1 条（不重放副作用），实际 %d", toolResults)
	}
}

// 闸门 3：长任务在预算内跑完，且早期埋下的关键事实在压缩后仍可被取用。
func TestBuriedFactSurvivesHeavyCompaction(t *testing.T) {
	r := newRig(t, nil)
	const needle = "蓝鲸-7"
	r.registerBigTool()
	cfg := loop.Config{
		Budget: budget.Budget{Tokens: 500000, Steps: 70},
		Compact: compact.Options{
			MaxToolOutputTokens: 500,
			SnipAfterTurns:      6,
			CollapseAtTokens:    2400,
			WindowLimitTokens:   3200,
			MicroMinRunTokens:   40,
			MicroMinAgeTurns:    4,
			TailKeep:            6,
		},
	}
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		switch {
		case req.Turn == 2:
			return loop.Action{
				Text: "记下：项目代号 " + needle + "，后续沿用",
				Tool: &loop.ToolCall{Name: "log.tail", Args: map[string]any{"path": "app.log"}},
			}
		case req.Turn >= 42:
			for _, m := range req.Messages {
				if strings.Contains(m.Content, needle) {
					return loop.Action{Text: "代号是 " + needle}
				}
			}
			return loop.Action{Text: "不记得了"}
		default:
			return loop.Action{Tool: &loop.ToolCall{Name: "log.tail", Args: map[string]any{"path": "app.log"}}}
		}
	}}

	out, err := r.loop(cfg).Run(context.Background(), "run-long", "tui:main", "跑一个很长的任务", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}
	if !strings.Contains(out.Answer, needle) {
		t.Fatalf("压缩后丢失了早期关键事实，答案=%q", out.Answer)
	}

	evs, err := r.store.Load("run-long")
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	compacted := 0
	layers := map[string]bool{}
	maxReqTokens := 0
	for _, e := range evs {
		switch e.Kind {
		case event.ContextCompacted:
			compacted++
			var p struct {
				Layers []string `json:"layers"`
				Tokens int      `json:"tokens_after"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			for _, l := range p.Layers {
				layers[l] = true
			}
		case event.ModelRequest:
			var p struct {
				Tokens int `json:"tokens"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.Tokens > maxReqTokens {
				maxReqTokens = p.Tokens
			}
		}
	}
	if compacted == 0 {
		t.Fatal("长任务应触发压缩，实际一次都没有")
	}
	if !layers["L4_collapse"] && !layers["L5_window"] {
		t.Fatalf("应触发 L4/L5 兜底层，实际层级 %v", layers)
	}
	if maxReqTokens > 6000 {
		t.Fatalf("单次请求 token 失控：%d", maxReqTokens)
	}
}

// 闸门 4：只追加不改前文时，prompt 前缀不被压缩打穿。
func TestPrefixStableWithoutPressure(t *testing.T) {
	r := newRig(t, nil)
	if err := os.WriteFile(filepath.Join(r.dir, "small.txt"), []byte("ok"), 0o644); err != nil {
		t.Fatal(err)
	}
	cfg := loop.Config{
		Budget: budget.Budget{Tokens: 200000, Steps: 20},
		Compact: compact.Options{
			MaxToolOutputTokens: 100000, SnipAfterTurns: 10000,
			CollapseAtTokens: 1 << 30, WindowLimitTokens: 1 << 30, TailKeep: 6,
		},
	}
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		if req.Turn < 10 {
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.read", Args: map[string]any{"path": "small.txt"}}}
		}
		return loop.Action{Text: "完成"}
	}}
	out, err := r.loop(cfg).Run(context.Background(), "run-prefix", "tui:main", "读十次", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s", out.State)
	}
	if out.MinPrefixHit < 0.95 {
		t.Fatalf("无压力时前缀命中率应接近 1，最低为 %.3f", out.MinPrefixHit)
	}
}

// 闸门 5：R3 动作必须 100% 落到确认卡，且卡里是原话；超时默认拒绝。
func TestR3AlwaysSurfacesConfirmCard(t *testing.T) {
	t.Run("无确认人则超时拒绝", func(t *testing.T) {
		r := newRig(t, nil)
		model := &fnModel{name: "fake", fn: func(loop.Request) loop.Action {
			return loop.Action{Tool: &loop.ToolCall{Name: "notify.send", Args: map[string]any{
				"to": "妈妈", "utterance": "我今晚 9 点回家",
			}}}
		}}
		out, err := r.loop(loop.Config{}).Run(context.Background(), "run-r3", "tui:main", "告诉妈妈", model, nil)
		if err != nil {
			t.Fatalf("run: %v", err)
		}
		if out.State != loop.StateFailed {
			t.Fatalf("连续拒绝后应 failed，得到 %s", out.State)
		}
		evs, _ := r.store.Load("run-r3")
		k := kinds(evs)
		if k[event.ApprovalRequested] != 3 || k[event.ApprovalResolved] != 3 {
			t.Fatalf("每次尝试都必须出确认卡，实际 %v", k)
		}
		for _, e := range evs {
			if e.Kind != event.ApprovalRequested {
				continue
			}
			var p struct {
				Confirm policy.Confirm `json:"confirm"`
			}
			if err := json.Unmarshal(e.Payload, &p); err != nil {
				t.Fatal(err)
			}
			if p.Confirm.Utterance != "我今晚 9 点回家" {
				t.Fatalf("确认卡必须带原话，实际 %q", p.Confirm.Utterance)
			}
		}
		reason := ""
		for _, e := range evs {
			if e.Kind == event.ToolDenied {
				var p struct {
					Reason string `json:"reason"`
				}
				_ = json.Unmarshal(e.Payload, &p)
				reason = p.Reason
			}
		}
		if !strings.Contains(reason, "超时") {
			t.Fatalf("超时应记为 denied_by_timeout，实际 %q", reason)
		}
		// 没有真的发出去
		if k[event.ToolResult] != 0 {
			t.Fatal("被拒绝的 R3 不得产生 tool_result")
		}
	})

	t.Run("确认后执行且只问一次", func(t *testing.T) {
		r := newRig(t, nil)
		turns := 0
		model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
			turns++
			if turns <= 2 {
				return loop.Action{Tool: &loop.ToolCall{Name: "notify.send", Args: map[string]any{
					"to": "妈妈", "utterance": "我今晚 9 点回家",
				}}}
			}
			return loop.Action{Text: "已告知"}
		}}
		ap := &yesApprover{}
		out, err := r.loop(loop.Config{}).Run(context.Background(), "run-r3-ok", "tui:main", "告诉妈妈", model, ap)
		if err != nil {
			t.Fatalf("run: %v", err)
		}
		if out.State != loop.StateDone {
			t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
		}
		// R3 每轮都要问：两次发送 = 两张确认卡
		if len(ap.asked) != 2 {
			t.Fatalf("R3 每次执行都要确认，实际问了 %d 次", len(ap.asked))
		}
		if ap.asked[0].Utterance != "我今晚 9 点回家" || ap.asked[0].Reversible {
			t.Fatalf("确认卡内容不对: %+v", ap.asked[0])
		}
	})

	t.Run("没给原话直接拒绝且不出卡", func(t *testing.T) {
		r := newRig(t, nil)
		model := &fnModel{name: "fake", fn: func(loop.Request) loop.Action {
			return loop.Action{Tool: &loop.ToolCall{Name: "notify.send", Args: map[string]any{"to": "妈妈"}}}
		}}
		out, _ := r.loop(loop.Config{}).Run(context.Background(), "run-r3-bad", "tui:main", "告诉妈妈", model, nil)
		if out.State != loop.StateFailed {
			t.Fatalf("应 failed，得到 %s", out.State)
		}
		evs, _ := r.store.Load("run-r3-bad")
		k := kinds(evs)
		if k[event.ApprovalRequested] != 0 {
			t.Fatal("缺原话时不应弹确认卡")
		}
		if k[event.ToolResult] != 0 {
			t.Fatal("缺原话时不得执行工具")
		}
	})
}

// 闸门 6：超限输出落 artifact，上下文只留摘要 + id。
func TestOversizedOutputGoesToArtifact(t *testing.T) {
	r := newRig(t, nil)
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "cat big.log"}}}
		}
		return loop.Action{Text: "看完了"}
	}}
	out, err := r.loop(loop.Config{}).Run(context.Background(), "run-art", "tui:main", "看大日志", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s", out.State)
	}
	evs, _ := r.store.Load("run-art")
	artifactID := ""
	for _, e := range evs {
		if e.Kind != event.ToolResult {
			continue
		}
		var p struct {
			Truncated  bool   `json:"truncated"`
			ArtifactID string `json:"artifact_id"`
			Summary    string `json:"summary"`
		}
		if err := json.Unmarshal(e.Payload, &p); err != nil {
			t.Fatal(err)
		}
		if !p.Truncated {
			t.Fatal("超限输出必须标记 truncated")
		}
		artifactID = p.ArtifactID
		if len(p.Summary) > 700 {
			t.Fatalf("上下文里的摘要过长: %d 字节", len(p.Summary))
		}
	}
	if artifactID == "" {
		t.Fatal("截断后必须给出 artifact id")
	}
	raw, err := os.ReadFile(filepath.Join(r.dir, "artifacts", "run-art", artifactID+".bin"))
	if err != nil {
		t.Fatalf("artifact 未落盘: %v", err)
	}
	if len(raw) < 2048 {
		t.Fatalf("artifact 内容应保留原文，实际 %d 字节", len(raw))
	}
}
