package acceptance

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"butler.dev/harness/internal/eval"
	"butler.dev/harness/internal/loop"
)

// planGoldScenario 是"计划模式"的标准剧本：写计划 → 请批准 → 落文件 → 收尾。
func planGoldScenario(t *testing.T) *rig {
	t.Helper()
	r := newRig(t, nil)
	if err := os.WriteFile(filepath.Join(r.dir, "n.txt"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		switch req.Turn {
		case 0:
			return loop.Action{Tool: &loop.ToolCall{Name: "plan.write", Args: map[string]any{
				"content": "# 方案\n1. 写 n.txt",
			}}}
		case 1:
			return loop.Action{Tool: &loop.ToolCall{Name: "plan.approve"}}
		case 2:
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.write", Args: map[string]any{
				"path": "n.txt", "content": "done",
			}}}
		}
		return loop.Action{Text: "完成"}
	}}
	if _, err := r.loop(loop.Config{PlanMode: true}).
		Run(context.Background(), "gold", "tui:main", "改文件", model, &yesApprover{}); err != nil {
		t.Fatalf("run: %v", err)
	}
	return r
}

// 闸门 19：行为骨架必须钉住"决策序列"。改 harness 时，任何一步顺序变化都要被看见。
func TestReplayPinsDecisionSequence(t *testing.T) {
	r := planGoldScenario(t)
	evs, err := r.store.Load("gold")
	if err != nil {
		t.Fatal(err)
	}
	got := eval.StoryOf(evs)

	want := []string{
		"start model=fake plan_mode=true",
		"plan mode enter",
		"think skills= catalog=0",
		"call plan.write",
		"plan written",
		"think skills= catalog=0",
		"call plan.approve",
		"confirm plan.approve reversible=false",
		"confirm→true timeout=false",
		"plan mode exit",
		"think skills= catalog=0",
		"call fs.write",
		"propose fs.write risk=R1",
		"result fs.write ok=true truncated=false",
		"think skills= catalog=0",
		"answer 完成",
		"finish done",
	}
	if err := got.Diff(eval.Story{Lines: want}); err != nil {
		t.Fatalf("行为骨架偏离预期: %v\n实际骨架:\n%s", err, got.Text())
	}

	// 骨架里不能出现正文：一旦掺进内容，golden 会因为模型换句话而天天空转。
	// 注意 "finish done" 里的 done 是状态名，不是正文。
	for _, line := range got.Lines {
		if strings.Contains(line, "方案") || strings.HasPrefix(line, "answer done") {
			t.Fatalf("骨架不该包含工具输出/文本正文，发现 %q", line)
		}
	}
}

// 闸门 20：基准必须真的能抓出漂移，否则它只是一个永远通过的摆设。
func TestReplayCatchesBehaviorDrift(t *testing.T) {
	dir := t.TempDir()
	golden := filepath.Join(dir, "plan.golden")

	base := eval.Story{Lines: []string{
		"start model=fake plan_mode=true",
		"plan written",
		"plan mode exit",
		"finish done",
	}}
	if err := eval.WriteGolden(golden, base); err != nil {
		t.Fatal(err)
	}
	if err := eval.Compare(golden, base); err != nil {
		t.Fatalf("同一份骨架应通过: %v", err)
	}

	// 漂移 1：中间少了一步（例如以后有人把 plan_written 事件删了）
	short := eval.Story{Lines: []string{"start model=fake plan_mode=true", "plan mode exit", "finish done"}}
	err := eval.Compare(golden, short)
	if err == nil || !strings.Contains(err.Error(), "第 2 行") {
		t.Fatalf("少一步应指到第 2 行，实际 %v", err)
	}

	// 漂移 2：拒绝类型变了（渲染层会跟着变，必须被挡住）
	drift := eval.Story{Lines: []string{
		"start model=fake plan_mode=true",
		"denied fs.write effect=deny",
		"plan mode exit",
		"finish done",
	}}
	err = eval.Compare(golden, drift)
	if err == nil || !strings.Contains(err.Error(), "denied fs.write effect=deny") {
		t.Fatalf("应报出实际内容，实际 %v", err)
	}

	// 漂移 3：多出一行（例如以后不小心把拒绝又记成 result）
	long := eval.Story{Lines: append(append([]string{}, base.Lines[:3]...),
		"result fs.write ok=false", "finish done")}
	err = eval.Compare(golden, long)
	if err == nil {
		t.Fatal("多出的拒绝被记成 result 时必须报错")
	}
	// 第一个分歧点在第 4 行：报位置比只报行数更容易定位
	if !strings.Contains(err.Error(), "第 4 行") {
		t.Fatalf("应指到第一处分歧的第 4 行，实际 %v", err)
	}
}

// 闸门 21：没有基准时不能"默认通过"——这是 eval 最容易变成摆设的方式。
func TestReplayRequiresGolden(t *testing.T) {
	missing := filepath.Join(t.TempDir(), "nope.golden")
	err := eval.Compare(missing, eval.Story{Lines: []string{"finish done"}})
	if err == nil {
		t.Fatal("缺少基准文件时必须报错，不许静默通过")
	}
	if !strings.Contains(err.Error(), "缺少基准") {
		t.Fatalf("报错要说明怎么修，实际 %v", err)
	}

	empty := filepath.Join(t.TempDir(), "empty.golden")
	if err := os.WriteFile(empty, []byte("\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := eval.Compare(empty, eval.Story{Lines: []string{"finish done"}}); err == nil {
		t.Fatal("空基准必须报错：空 golden 会让任何骨架都对不上却看不出原因")
	}
}
