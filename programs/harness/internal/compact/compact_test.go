package compact

import (
	"strings"
	"testing"
)

func mk(id string, turn int, kind string, content string) Msg {
	return Msg{ID: id, Turn: turn, Kind: kind, Role: RoleObservation, Content: content}
}

func TestLayersFireInOrder(t *testing.T) {
	opt := Options{
		MaxToolOutputTokens: 50,
		SnipAfterTurns:      3,
		CollapseAtTokens:    400,
		WindowLimitTokens:   600,
		MicroMinRunTokens:   40,
		MicroMinAgeTurns:    2,
		TailKeep:            4,
	}
	p := NewPipeline(opt)
	var msgs []Msg
	msgs = append(msgs, Msg{ID: "sys", Role: RoleSystem, Kind: KindText, Content: "你是 Butler", Pinned: true})
	for i := 0; i < 20; i++ {
		msgs = append(msgs, mk(
			"o-"+string(rune('a'+i)), i, KindObservation,
			strings.Repeat("工具输出行 ", 120),
		))
		msgs = append(msgs, Msg{
			ID: "d-" + string(rune('a'+i)), Turn: i, Kind: KindDecision,
			Role: RoleAssistant, Content: "决定 " + string(rune('a'+i)),
		})
	}
	res := p.Apply(msgs, 20, "1. 读文件\n2. 汇报", "用户偏好：简短", "step 3/5")
	if len(res.Layers) < 3 {
		t.Fatalf("应至少触发 3 层压缩，实际 %v", res.Layers)
	}
	if res.TokensAfter >= res.TokensBefore {
		t.Fatalf("压缩后 token 应下降：before=%d after=%d", res.TokensBefore, res.TokensAfter)
	}
	// 压缩后计划必须被复活
	found := false
	for _, m := range res.Messages {
		if m.Kind == KindPlan && strings.Contains(m.Content, "读文件") {
			found = true
		}
	}
	if !found {
		t.Fatal("压缩后必须重新注入计划")
	}
}

func TestDecisionSurvivesCollapse(t *testing.T) {
	opt := Options{MaxToolOutputTokens: 1000, SnipAfterTurns: 1000, CollapseAtTokens: 300, WindowLimitTokens: 100000}
	p := NewPipeline(opt)
	var msgs []Msg
	for i := 0; i < 30; i++ {
		msgs = append(msgs, Msg{
			ID: "d-" + string(rune('A'+i)), Turn: i, Kind: KindDecision, Role: RoleAssistant,
			Content: "关键决定：代号 蓝鲸-7 已确认",
		})
		msgs = append(msgs, mk("o-"+string(rune('A'+i)), i, KindObservation, strings.Repeat("噪声 ", 200)))
	}
	res := p.Apply(msgs, 30, "", "", "")
	if len(res.Layers) == 0 {
		t.Fatal("应触发折叠")
	}
	hit := false
	for _, m := range res.Messages {
		if strings.Contains(m.Content, "蓝鲸-7") {
			hit = true
		}
	}
	if !hit {
		t.Fatal("折叠后关键决定不得丢失")
	}
}

func TestPrefixStableOnAppendOnly(t *testing.T) {
	opt := DefaultOptions()
	opt.MaxToolOutputTokens = 100000
	opt.SnipAfterTurns = 10000
	opt.CollapseAtTokens = 1 << 30
	opt.WindowLimitTokens = 1 << 30
	p := NewPipeline(opt)
	msgs := []Msg{{ID: "sys", Role: RoleSystem, Kind: KindText, Content: "系统提示", Pinned: true}}
	for i := 0; i < 12; i++ {
		msgs = append(msgs, Msg{ID: "o" + string(rune('a'+i)), Turn: i, Kind: KindObservation, Content: "小结果"})
		res := p.Apply(msgs, i, "", "", "")
		if i > 0 && res.PrefixHitRatio < 0.95 {
			t.Fatalf("只追加不改前文时前缀命中率应接近 1，第 %d 轮为 %.3f", i, res.PrefixHitRatio)
		}
	}
}
