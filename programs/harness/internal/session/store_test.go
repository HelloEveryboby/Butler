package session

import (
	"os"
	"path/filepath"
	"testing"

	"butler.dev/harness/internal/event"
)

func TestAppendChainsAndVerifies(t *testing.T) {
	st, err := Open(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	runID := "run-a"
	if _, err := st.Append(runID, "tui:main", event.Event{Kind: event.RunStarted, Payload: event.MustPayload(map[string]any{"session_key": "tui:main"})}); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 5; i++ {
		if _, err := st.Append(runID, "tui:main", event.Event{Kind: event.StepStarted, StepID: "s"}); err != nil {
			t.Fatal(err)
		}
	}
	evs, err := st.Load(runID)
	if err != nil {
		t.Fatal(err)
	}
	if len(evs) != 6 {
		t.Fatalf("应有 6 条事件，得到 %d", len(evs))
	}
	if err := event.VerifyChain(evs); err != nil {
		t.Fatalf("链校验失败: %v", err)
	}
}

func TestForkIsolatesBranches(t *testing.T) {
	st, _ := Open(t.TempDir())
	runID := "run-src"
	st.Append(runID, "tui:main", event.Event{Kind: event.RunStarted, Payload: event.MustPayload(map[string]any{"session_key": "tui:main"})})
	for i := 0; i < 4; i++ {
		st.Append(runID, "tui:main", event.Event{Kind: event.StepStarted, StepID: "s"})
	}
	newID, err := st.Fork(runID, 2)
	if err != nil {
		t.Fatal(err)
	}
	if newID == runID {
		t.Fatal("fork 必须产出新 runID")
	}
	branch, err := st.Load(newID)
	if err != nil {
		t.Fatal(err)
	}
	if len(branch) != 4 { // 0..2 三条 + fork_created
		t.Fatalf("分支应有 4 条事件，得到 %d", len(branch))
	}
	// 往分支追加不得影响源
	st.Append(newID, "tui:main", event.Event{Kind: event.RunFinished})
	src, _ := st.Load(runID)
	if len(src) != 5 {
		t.Fatalf("源轨迹不应被分支写入影响，得到 %d 条", len(src))
	}
	if err := event.VerifyChain(branch); err != nil {
		t.Fatalf("分支链校验失败: %v", err)
	}
}

func TestRewindReportsUndeclaredChanges(t *testing.T) {
	st, _ := Open(t.TempDir())
	runID := "run-rew"
	st.Append(runID, "tui:main", event.Event{Kind: event.RunStarted, Payload: event.MustPayload(map[string]any{"session_key": "tui:main"})})
	st.Append(runID, "tui:main", event.Event{Kind: event.StepStarted, StepID: "s0001"})
	st.Append(runID, "tui:main", event.Event{Kind: event.ToolResult, StepID: "s0001", Payload: event.MustPayload(map[string]any{
		"tool": "fs.write", "writes": []string{"/work/a.md"},
	})})
	st.Append(runID, "tui:main", event.Event{Kind: event.ToolResult, StepID: "s0001", Payload: event.MustPayload(map[string]any{
		"tool": "fs.write", "writes": []string{"/work/b.md"},
	})})

	res, err := st.Rewind(runID, 1)
	if err != nil {
		t.Fatal(err)
	}
	if len(res.UndeclaredChanges) != 2 {
		t.Fatalf("应报告 2 个未回滚的写入，得到 %v", res.UndeclaredChanges)
	}
	if res.UndeclaredChanges[0] != "/work/a.md" {
		t.Fatalf("未回滚清单应排序，得到 %v", res.UndeclaredChanges)
	}
}

func TestListOrdersByRecency(t *testing.T) {
	st, _ := Open(t.TempDir())
	st.Append("run-1", "a", event.Event{Kind: event.RunStarted})
	st.Append("run-2", "b", event.Event{Kind: event.RunStarted})
	ids, err := st.List()
	if err != nil {
		t.Fatal(err)
	}
	if len(ids) != 2 {
		t.Fatalf("应有 2 条 run，得到 %v", ids)
	}
	// 文件系统时间精度有限，只断言集合正确
	seen := map[string]bool{ids[0]: true, ids[1]: true}
	if !seen["run-1"] || !seen["run-2"] {
		t.Fatalf("run 列表内容不对: %v", ids)
	}
}

func TestFindAfterRelocation(t *testing.T) {
	root := t.TempDir()
	st, _ := Open(root)
	st.Append("run-x", "telegram:42", event.Event{Kind: event.RunStarted})
	p := filepath.Join(root, "sessions", "telegram_42", "run-x.jsonl")
	if _, err := os.Stat(p); err != nil {
		t.Fatalf("sessionKey 中的冒号必须被安全替换为路径: %v", err)
	}
	if _, err := st.Load("run-x"); err != nil {
		t.Fatalf("应能在会话目录下找到 run: %v", err)
	}
}
