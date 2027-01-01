package acceptance

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"butler.dev/harness/internal/repomap"
)

// 闸门 28：地图必须能回答"该从哪个文件看起"，并且输出可复现、守住预算。
func TestRepoMapAnswersWhereToStart(t *testing.T) {
	m, err := repomap.Build("..")
	if err != nil {
		t.Fatalf("build: %v", err)
	}
	// 种子按"概念名 + 标识符"给（agent 真实用法就是拿符号名去搜）；
	// 纯中文长句只能尽力而为，这一点写在 README 的已知限制里，不当成承诺。
	cases := []struct{ query, want string }{
		{"计划模式 plan PlanMode", "internal/plan/plan.go"},
		{"沙箱 sandbox bwrap 拒绝", "internal/sandbox/sandbox.go"},
		{"事件 event hash 哈希", "internal/event/event.go"},
		{"工具检索 toolret 候选", "internal/toolret/toolret.go"},
	}
	for _, c := range cases {
		m.Rank(c.query)
		top := m.Top(5)
		found := false
		for _, f := range top {
			if f.Path == c.want {
				found = true
			}
		}
		if !found {
			var ps []string
			for _, f := range top {
				ps = append(ps, f.Path)
			}
			t.Fatalf("query=%q 的 top5 里没有 %s：%v", c.query, c.want, ps)
		}
	}

	out := m.Render(150, "沙箱 拒绝")
	if strings.TrimSpace(out) == "" {
		t.Fatal("地图为空")
	}
	// 预算要真守住：150 token ≈ 600 字符，留 20% 余量
	if n := len([]rune(out)); n > 150*4*1.2 {
		t.Fatalf("渲染 %d 字符，超出 150 token 预算太多", n)
	}
	// 可复现：同一 query 两次渲染逐字节一致
	if again := m.Render(150, "沙箱 拒绝"); again != out {
		t.Fatal("两次渲染不一致")
	}
}

// 闸门 29：坏文件不能把整张地图带崩——仓库里出现半成品/语法错的文件是常态。
func TestRepoMapToleratesBrokenFile(t *testing.T) {
	dir := t.TempDir()
	write := func(name, body string) {
		p := filepath.Join(dir, name)
		_ = os.MkdirAll(filepath.Dir(p), 0o755)
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	write("a/good.go", "package a\n\n// 计划 hello\nfunc Good() {}\n")
	write("b/broken.go", "package b\n\nfunc Broken( {\n")
	write("c/doc.md", "见 a/good.go\n")

	m, err := repomap.Build(dir)
	if err != nil {
		t.Fatalf("坏文件不该让 Build 失败: %v", err)
	}
	files := m.Files()
	if len(files) != 2 {
		var ps []string
		for _, f := range files {
			ps = append(ps, f.Path)
		}
		t.Fatalf("应保留 2 个可读文件（跳过 broken），实际 %d：%v", len(files), ps)
	}
	if m.Render(80, "计划") == "" {
		t.Fatal("地图为空")
	}
}
