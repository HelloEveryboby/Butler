package repomap

import (
	"strings"
	"testing"
)

const root = "../.."

func TestBuildExtractsSymbolsAndImports(t *testing.T) {
	m, err := Build(root)
	if err != nil {
		t.Fatalf("build: %v", err)
	}
	files := m.Files()
	if len(files) < 10 {
		t.Fatalf("文件数太少，走到 %d 个", len(files))
	}
	var loop *File
	for i := range files {
		if files[i].Path == "internal/loop/loop.go" {
			loop = &files[i]
		}
	}
	if loop == nil {
		t.Fatal("找不到 internal/loop/loop.go")
	}
	if len(loop.Symbols) == 0 {
		t.Fatal("没有解析到顶层符号")
	}
	var hasRun, hasImport bool
	for _, s := range loop.Symbols {
		if s == "Run" {
			hasRun = true
		}
	}
	for _, im := range loop.Imports {
		if strings.HasSuffix(im, "internal/compact") {
			hasImport = true
		}
	}
	if !hasRun {
		t.Fatalf("符号里应有 Run，实际 %v", loop.Symbols)
	}
	if !hasImport {
		t.Fatalf("import 里应有 internal/compact，实际 %v", loop.Imports)
	}
}

// 排序必须可复现：同一仓库、同一 query，两次渲染逐字节相同。
func TestRenderDeterministic(t *testing.T) {
	m1, _ := Build(root)
	m2, _ := Build(root)
	a := m1.Render(300, "沙箱 拒绝")
	b := m2.Render(300, "沙箱 拒绝")
	if a != b {
		t.Fatalf("两次渲染不一致:\n%s\n---\n%s", a, b)
	}
	if a == "" {
		t.Fatal("渲染为空")
	}
}

func TestRenderRespectsBudget(t *testing.T) {
	m, _ := Build(root)
	for _, budget := range []int{40, 120, 400} {
		out := m.Render(budget, "工具 检索")
		used := 0
		for _, line := range strings.Split(strings.TrimSuffix(out, "\n"), "\n") {
			if line == "" {
				continue
			}
			used += estTokens(line) + 1
		}
		if used > budget {
			t.Fatalf("预算 %d 超了，实际 %d", budget, used)
		}
	}
	// 预算越大，能看到的文件不少于小预算（单调性）
	small := len(strings.Split(strings.TrimSuffix(m.Render(40, "工具 检索"), "\n"), "\n"))
	big := len(strings.Split(strings.TrimSuffix(m.Render(400, "工具 检索"), "\n"), "\n"))
	if big < small {
		t.Fatalf("预算变大反而少了文件: %d < %d", big, small)
	}
}

// 相关性：问"计划模式"时，plan / loop 应该在很前面；问"沙箱"时 sandbox 应该在前。
func TestRankPutsRelevantFilesFirst(t *testing.T) {
	cases := []struct{ query, want string }{
		{"计划模式 plan", "internal/plan/plan.go"},
		{"沙箱 sandbox bwrap", "internal/sandbox/sandbox.go"},
		{"工具检索 候选", "internal/toolret/toolret.go"},
		{"事件 哈希 hash", "internal/event/event.go"},
	}
	m, _ := Build(root)
	for _, c := range cases {
		m.Rank(c.query)
		top := m.Top(10)
		found := -1
		for i, f := range top {
			if f.Path == c.want {
				found = i
				break
			}
		}
		if found < 0 {
			var paths []string
			for _, f := range top {
				paths = append(paths, f.Path)
			}
			t.Errorf("query=%q 的 top10 里没有 %s：%v", c.query, c.want, paths)
			continue
		}
		if found > 3 {
			t.Errorf("query=%q 时 %s 排在第 %d 位，太靠后", c.query, c.want, found+1)
		}
	}
}

// 空 query 也必须给出可用地图（退化为全局 PageRank），不能返回空。
func TestRankWithoutSeedsStillWorks(t *testing.T) {
	m, _ := Build(root)
	out := m.Render(200, "")
	if strings.TrimSpace(out) == "" {
		t.Fatal("没有种子时也该有地图")
	}
	if !strings.Contains(out, "internal/loop/loop.go") {
		t.Fatalf("无种子时核心文件应在场，实际：\n%s", out)
	}
}
