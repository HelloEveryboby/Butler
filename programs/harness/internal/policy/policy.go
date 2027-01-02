// Package policy 实现权限网关：deny-first + 四档风险 + 确认卡。
// 与 coding agent 不同，Butler 的高风险动作是"对外说出去 / 花钱 / 替用户承诺"，
// 所以风险按「外部副作用可撤销性」排，不按文件路径排。
package policy

import (
	"strings"
	"sync"
)

type Risk int

const (
	R0 Risk = iota // 只读
	R1             // 本机可逆写
	R2             // 本机不可逆
	R3             // 对外副作用：发消息 / 下单 / 拨号 / 发布
)

func (r Risk) String() string {
	switch r {
	case R0:
		return "R0"
	case R1:
		return "R1"
	case R2:
		return "R2"
	case R3:
		return "R3"
	}
	return "R?"
}

type Effect int

const (
	Allow Effect = iota
	Ask
	Deny
)

func (e Effect) String() string {
	switch e {
	case Allow:
		return "allow"
	case Ask:
		return "ask"
	case Deny:
		return "deny"
	}
	return "?"
}

type Scope int

const (
	ScopePolicy  Scope = iota // 组织策略，会话不可改
	ScopeUser                 // 用户设置
	ScopeSession              // 本次会话的临时允许
)

type Rule struct {
	Effect  Effect `json:"effect"`
	Tool    string `json:"tool"`
	Pattern string `json:"pattern"`
	Scope   Scope  `json:"scope"`
}

// Call 是一次待判定的动作。Utterance 是"将要说出去的原文"，
// R3 必须给出，否则直接拒绝——没有原话的确认卡等于没有确认。
type Call struct {
	Tool      string
	Risk      Risk
	Target    string
	Utterance string
	Writes    []string
}

type Confirm struct {
	Target      string `json:"target"`
	Utterance   string `json:"utterance"`
	Reversible  bool   `json:"reversible"`
	TimeoutDeny bool   `json:"timeout_deny"`
	Reason      string `json:"reason"`
}

type Decision struct {
	Effect  Effect   `json:"effect"`
	Reason  string   `json:"reason"`
	Confirm *Confirm `json:"confirm,omitempty"`
}

// Gate 的求值顺序是全系统的安全不变量，改动等于改变信任模型：
//  1. deny（策略 + 用户）永远最先，即使 allow 规则更具体；
//  2. R3 一律 Ask，任何会话授权都不能豁免；
//  3. 会话授权只覆盖 R0–R2；
//  4. 默认按风险档：R0/R1 放行，R2 Ask。
type Gate struct {
	mu          sync.RWMutex
	policyRules []Rule
	userRules   []Rule
	session     map[string]bool
}

func NewGate(policyRules, userRules []Rule) *Gate {
	return &Gate{policyRules: policyRules, userRules: userRules, session: map[string]bool{}}
}

func (g *Gate) Check(c Call) Decision {
	all := append(append([]Rule{}, g.policyRules...), g.userRules...)
	for _, r := range all {
		if r.Effect == Deny && r.match(c) {
			return Decision{Effect: Deny, Reason: "命中拒绝规则：" + describe(r)}
		}
	}

	if c.Risk == R3 {
		if strings.TrimSpace(c.Utterance) == "" {
			return Decision{Effect: Deny, Reason: "R3 动作必须给出将要说出的原话，缺失即拒绝"}
		}
		return Decision{
			Effect: Ask,
			Reason: "R3 对外副作用，必须人工确认",
			Confirm: &Confirm{
				Target:      c.Target,
				Utterance:   c.Utterance,
				Reversible:  false,
				TimeoutDeny: true,
				Reason:      "对外发送/承诺类动作不可撤回",
			},
		}
	}

	g.mu.RLock()
	granted := g.session[key(c.Tool, c.Target)]
	g.mu.RUnlock()
	if granted {
		return Decision{Effect: Allow, Reason: "本次会话已授权"}
	}
	for _, r := range all {
		if r.Effect == Allow && r.match(c) {
			return Decision{Effect: Allow, Reason: "命中放行规则：" + describe(r)}
		}
	}

	switch c.Risk {
	case R0, R1:
		return Decision{Effect: Allow, Reason: "默认放行（" + c.Risk.String() + "）"}
	default:
		return Decision{
			Effect: Ask,
			Reason: "默认需确认（" + c.Risk.String() + "）",
			Confirm: &Confirm{
				Target:      c.Target,
				Utterance:   c.Utterance,
				Reversible:  false,
				TimeoutDeny: true,
				Reason:      "本机不可逆操作",
			},
		}
	}
}

// GrantSession 记录一次人工批准。R3 不允许写入会话授权（每次都要问）。
func (g *Gate) GrantSession(c Call) {
	if c.Risk == R3 {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	g.session[key(c.Tool, c.Target)] = true
}

// ClearSession 在 resume / fork 时调用：会话临时授权不跨进程继承。
func (g *Gate) ClearSession() {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.session = map[string]bool{}
}

// PolicyRules / UserRules 供子 agent 继承策略（子 agent 不得继承会话授权）。
func (g *Gate) PolicyRules() []Rule { return append([]Rule{}, g.policyRules...) }
func (g *Gate) UserRules() []Rule   { return append([]Rule{}, g.userRules...) }

func (g *Gate) SessionGrants() int {
	g.mu.RLock()
	defer g.mu.RUnlock()
	return len(g.session)
}

func (r Rule) match(c Call) bool {
	if r.Tool != "*" && r.Tool != c.Tool {
		return false
	}
	if r.Pattern == "" || r.Pattern == "*" {
		return true
	}
	targets := append([]string{c.Target}, c.Writes...)
	for _, t := range targets {
		if t == "" {
			continue
		}
		if prefix, ok := dirPrefix(r.Pattern); ok {
			// 目录通配按"目录边界"判：`/etc/**` 必须拦住 /etc/passwd，
			// 但不能连 /etcetera 一起算进去。
			if t == prefix || strings.HasPrefix(t, prefix+"/") {
				return true
			}
			continue
		}
		if t == r.Pattern || strings.HasPrefix(t, r.Pattern) {
			return true
		}
	}
	return false
}

// dirPrefix 把 `/etc/**`、`/etc/*` 这类写法归一成目录前缀。
// 没有这层归一，规则里的 `**` 会静默失效——写规则的人以为拦住了整个目录，
// 实际一个都没拦到，这比没有规则更危险。
func dirPrefix(pattern string) (string, bool) {
	for _, suffix := range []string{"/**", "/*"} {
		if strings.HasSuffix(pattern, suffix) {
			return strings.TrimSuffix(pattern, suffix), true
		}
	}
	return "", false
}

func describe(r Rule) string {
	pat := r.Pattern
	if pat == "" {
		pat = "*"
	}
	return r.Tool + "(" + pat + ")"
}

func key(tool, target string) string { return tool + "|" + target }
