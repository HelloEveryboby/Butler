package policy

import (
	"fmt"
	"testing"
)

func TestDenyBeatsAllow(t *testing.T) {
	g := NewGate(
		[]Rule{{Effect: Deny, Tool: "fs.read", Pattern: ".env", Scope: ScopePolicy}},
		[]Rule{{Effect: Allow, Tool: "*", Pattern: "*", Scope: ScopeUser}},
	)
	if d := g.Check(Call{Tool: "fs.read", Risk: R0, Target: ".env"}); d.Effect != Deny {
		t.Fatalf("deny 必须优先于更宽泛的 allow，得到 %s", d.Effect)
	}
	if d := g.Check(Call{Tool: "fs.read", Risk: R0, Target: "notes.md"}); d.Effect != Allow {
		t.Fatalf("非 .env 路径应放行，得到 %s", d.Effect)
	}
}

func TestR3AlwaysNeedsConfirmWithLiteral(t *testing.T) {
	// 30 条不同目标的 R3 动作，全部必须落到确认卡，且卡片里带原话
	g := NewGate(nil, []Rule{{Effect: Allow, Tool: "*", Pattern: "*", Scope: ScopeUser}})
	for i := 0; i < 30; i++ {
		c := Call{
			Tool:      "notify.send",
			Risk:      R3,
			Target:    fmt.Sprintf("contact-%02d", i),
			Utterance: fmt.Sprintf("今晚 %d 点回家", i),
		}
		d := g.Check(c)
		if d.Effect != Ask {
			t.Fatalf("case %d: R3 必须 Ask，得到 %s", i, d.Effect)
		}
		if d.Confirm == nil || d.Confirm.Utterance != c.Utterance {
			t.Fatalf("case %d: 确认卡必须带将要说出的原话", i)
		}
		if !d.Confirm.TimeoutDeny {
			t.Fatalf("case %d: 确认卡超时必须默认拒绝", i)
		}
	}
}

func TestR3WithoutUtteranceIsDenied(t *testing.T) {
	g := NewGate(nil, []Rule{{Effect: Allow, Tool: "*", Pattern: "*", Scope: ScopeUser}})
	d := g.Check(Call{Tool: "notify.send", Risk: R3, Target: "mom"})
	if d.Effect != Deny {
		t.Fatalf("没给出原话的 R3 必须拒绝，得到 %s", d.Effect)
	}
}

func TestSessionGrantCoversR2Only(t *testing.T) {
	g := NewGate(nil, nil)
	write := Call{Tool: "fs.write", Risk: R2, Target: "notes.md"}
	if d := g.Check(write); d.Effect != Ask {
		t.Fatalf("R2 默认应 Ask，得到 %s", d.Effect)
	}
	g.GrantSession(write)
	if d := g.Check(write); d.Effect != Allow {
		t.Fatalf("授权后同一目标应放行，得到 %s", d.Effect)
	}
	r3 := Call{Tool: "notify.send", Risk: R3, Target: "mom", Utterance: "我晚点到"}
	g.GrantSession(r3)
	if g.SessionGrants() != 1 {
		t.Fatalf("R3 不得写入会话授权，当前授权数 %d", g.SessionGrants())
	}
	if d := g.Check(r3); d.Effect != Ask {
		t.Fatalf("R3 即使有会话授权也必须 Ask，得到 %s", d.Effect)
	}
	g.ClearSession()
	if g.SessionGrants() != 0 {
		t.Fatal("ClearSession 必须清空会话授权")
	}
}

func TestRiskDefaults(t *testing.T) {
	g := NewGate(nil, nil)
	cases := []struct {
		risk Risk
		want Effect
	}{
		{R0, Allow}, {R1, Allow}, {R2, Ask},
	}
	for _, c := range cases {
		if d := g.Check(Call{Tool: "x", Risk: c.risk}); d.Effect != c.want {
			t.Fatalf("%s 期望 %s，得到 %s", c.risk, c.want, d.Effect)
		}
	}
}
