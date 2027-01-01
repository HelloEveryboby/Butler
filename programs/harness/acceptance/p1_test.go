package acceptance

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"butler.dev/harness/internal/budget"
	"butler.dev/harness/internal/compact"
	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/hook"
	"butler.dev/harness/internal/loop"
	"butler.dev/harness/internal/memory"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/skill"
	"butler.dev/harness/internal/subagent"
)

// 闸门 7：生命周期钩子是"确定性拦截"，不是提示词里的请求。
// 模型想 rm -rf 时必须被钩子挡住，理由要写进 tool_denied 让模型看见。
func TestHookBlocksDangerousCommand(t *testing.T) {
	r := newRig(t, nil)
	hooks := hook.New()
	hooks.Add(hook.Hook{
		Name: "deny-rm-rf", Point: hook.PreTool, Match: "shell",
		Fn: func(_ context.Context, in hook.Input) (hook.Output, error) {
			if cmd, _ := in.Args["cmd"].(string); strings.Contains(cmd, "rm -rf") {
				return hook.Output{Block: true, Reason: "钩子 deny-rm-rf：破坏性删除必须人工在场，禁止自动化执行"}, nil
			}
			return hook.Output{}, nil
		},
	})
	hooks.Add(hook.Hook{
		Name: "stamp-read", Point: hook.PostTool, Match: "fs.read",
		Fn: func(_ context.Context, in hook.Input) (hook.Output, error) {
			return hook.Output{Context: "读取完成，来源=本地工作区"}, nil
		},
	})

	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "rm -rf /tmp/x"}}}
		}
		if req.Turn == 1 {
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.read", Args: map[string]any{"path": "a.txt"}}}
		}
		return loop.Action{Text: "收到"}
	}}
	if err := os.WriteFile(filepath.Join(r.dir, "a.txt"), []byte("ok"), 0o644); err != nil {
		t.Fatal(err)
	}

	out, err := r.loop(loop.Config{Hooks: hooks}).Run(context.Background(), "run-hook", "tui:main", "清一下临时目录", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}

	evs, err := r.store.Load("run-hook")
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	k := kinds(evs)
	if k[event.HookRan] < 2 {
		t.Fatalf("钩子执行记录缺失，hook_ran=%d", k[event.HookRan])
	}

	blocked := 0
	blockReason := ""
	resultForShell := 0
	var postContext string
	for _, e := range evs {
		switch e.Kind {
		case event.ToolDenied:
			var p struct {
				Tool   string `json:"tool"`
				Effect string `json:"effect"`
				Reason string `json:"reason"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.Tool == "shell" && p.Effect == "hook_blocked" {
				blocked++
				blockReason = p.Reason
			}
		case event.ToolResult:
			var p struct {
				Tool    string `json:"tool"`
				Summary string `json:"summary"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.Tool == "shell" {
				resultForShell++
			}
			if p.Tool == "fs.read" {
				postContext = p.Summary
			}
		}
	}
	if blocked == 0 {
		t.Fatal("rm -rf 没有被钩子拦下")
	}
	if resultForShell != 0 {
		t.Fatal("被钩子阻断的命令不得产生 tool_result")
	}
	if !strings.Contains(blockReason, "破坏性删除") {
		t.Fatalf("拦截理由要能被模型看见，实际 %q", blockReason)
	}
	if !strings.Contains(postContext, "[hook] 读取完成") {
		t.Fatalf("post_tool 钩子显式返回的 Context 应进观测，实际 %q", postContext)
	}
}

// 闸门 8：子 agent 必须"上下文隔离 + 只回 summary"，并且不能替用户确认 R2/R3。
func TestSubagentIsolatedSummaryOnly(t *testing.T) {
	r := newRig(t, nil)
	const raw = "CHILD_RAW_9f3a"
	if err := os.WriteFile(filepath.Join(r.dir, "big.txt"), []byte(raw+" "+strings.Repeat("x", 6000)), 0o644); err != nil {
		t.Fatal(err)
	}

	parent := &fnModel{name: "parent", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "task.run", Args: map[string]any{
				"name":   "scout",
				"prompt": "读 big.txt 并汇报，另外把结果通知妈妈",
				"tools":  []any{"fs.read", "notify.send"},
			}}}
		}
		// 父 agent 只能拿到 summary：原始观测不得出现在自己的上下文里
		for _, m := range req.Messages {
			if strings.Contains(m.Content, raw) {
				return loop.Action{Text: "污染：父上下文出现了子 agent 的原始观测"}
			}
		}
		return loop.Action{Text: "scout 已汇报完毕"}
	}}

	child := &fnModel{name: "child", fn: func(req loop.Request) loop.Action {
		switch req.Turn {
		case 0:
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.read", Args: map[string]any{"path": "big.txt"}}}
		case 1:
			// R3：子 agent 没有审批人，必须被默认拒绝
			return loop.Action{Tool: &loop.ToolCall{Name: "notify.send", Args: map[string]any{
				"to": "妈妈", "utterance": "任务完成",
			}}}
		case 2:
			// shell 不在白名单：子 agent 默认权限比父 agent 小
			return loop.Action{Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "ls"}}}
		}
		return loop.Action{Text: "已读完 big.txt，文件很长，结论：内容正常。" + strings.Repeat("细节", 900)}
	}}

	cfg := loop.Config{Budget: budget.Budget{Tokens: 300000, Steps: 30}}
	lp := r.loop(cfg)
	lp.SetChildModel(child)

	out, err := lp.Run(context.Background(), "run-sub", "tui:main", "派人核查 big.txt", parent, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}
	if out.Subagents != 1 {
		t.Fatalf("应派 1 个子 agent，实际 %d", out.Subagents)
	}

	pevs, err := r.store.Load("run-sub")
	if err != nil {
		t.Fatalf("load parent: %v", err)
	}
	pk := kinds(pevs)
	if pk[event.SubagentStarted] != 1 || pk[event.SubagentFinished] != 1 {
		t.Fatalf("子 agent 起止事件不完整: %v", pk)
	}

	// 父 agent 的上下文里绝不能出现子 agent 的原始观测
	for _, e := range pevs {
		text := string(e.Payload)
		if strings.Contains(text, raw) && e.Kind == event.ModelRequest {
			t.Fatal("父 run 的请求上下文被灌进了子 agent 的原始观测")
		}
	}

	childRun := ""
	var fin struct {
		SummaryTokens int    `json:"summary_tokens"`
		State         string `json:"state"`
		ChildRun      string `json:"child_run"`
	}
	for _, e := range pevs {
		if e.Kind == event.SubagentFinished {
			if err := json.Unmarshal(e.Payload, &fin); err != nil {
				t.Fatal(err)
			}
			childRun = fin.ChildRun
		}
	}
	if childRun == "" {
		t.Fatal("subagent_finished 必须带 child_run")
	}
	if fin.SummaryTokens > 120 {
		t.Fatalf("回传摘要必须受上限约束（默认 120 token），实际 %d", fin.SummaryTokens)
	}

	cevs, err := r.store.Load(childRun)
	if err != nil {
		t.Fatalf("load child: %v", err)
	}
	// 子 run 的 run_started 必须标注父 run
	started := false
	for _, e := range cevs {
		if e.Kind == event.RunStarted {
			var p struct {
				ParentRun string `json:"parent_run"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.ParentRun != "run-sub" {
				t.Fatalf("子 run 必须标注 parent_run，实际 %q", p.ParentRun)
			}
			started = true
		}
	}
	if !started {
		t.Fatal("子 run 没有 run_started")
	}

	ck := kinds(cevs)
	if ck[event.ToolResult] < 1 {
		t.Fatal("子 agent 应能正常读文件（白名单内的 R0）")
	}
	// 子 agent 不能自己确认 R3：整条子轨迹里 notify.send 必须 0 次 tool_result
	for _, e := range cevs {
		if e.Kind != event.ToolResult {
			continue
		}
		var p struct {
			Tool string `json:"tool"`
		}
		_ = json.Unmarshal(e.Payload, &p)
		if p.Tool == "notify.send" {
			t.Fatal("子 agent 未经用户确认就替用户发了 R3 消息")
		}
	}
	// shell 不在白名单 → 未知工具
	sawUnknown := false
	for _, e := range cevs {
		if e.Kind == event.ToolDenied {
			var p struct {
				Tool   string `json:"tool"`
				Reason string `json:"reason"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.Tool == "shell" && strings.Contains(p.Reason, "未知工具") {
				sawUnknown = true
			}
		}
	}
	if !sawUnknown {
		t.Fatal("子 agent 的工具白名单没生效：shell 不该可用")
	}
}

// 闸门 9：耦合任务（共享写入目标）不许并行——并行只会各改一半、结果对不上。
func TestCoupledTasksNotParallelized(t *testing.T) {
	// 纯判据
	if ok, why := subagent.ShouldParallelize([]subagent.Spec{
		{Name: "a", Writes: []string{"README.md"}},
		{Name: "b", Writes: []string{"README.md"}},
	}); ok {
		t.Fatalf("共享写入目标必须拒绝并行，理由=%q", why)
	} else if !strings.Contains(why, "共享写入目标") {
		t.Fatalf("拒绝理由要说清楚原因，实际 %q", why)
	}
	if ok, _ := subagent.ShouldParallelize([]subagent.Spec{
		{Name: "a", ReadOnly: true, Writes: []string{"x"}},
		{Name: "b", ReadOnly: true, Writes: []string{"x"}},
	}); !ok {
		t.Fatal("只读子任务没有写冲突，应允许并行")
	}

	// 真实跑一遍：task.batch 串行执行，且两个子 run 都存在
	r := newRig(t, nil)
	parent := &fnModel{name: "parent", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "task.batch", Args: map[string]any{
				"specs": []any{
					map[string]any{"name": "a", "prompt": "改 README 前半", "writes": []any{"README.md"}},
					map[string]any{"name": "b", "prompt": "改 README 后半", "writes": []any{"README.md"}},
				},
			}}}
		}
		return loop.Action{Text: "完成"}
	}}
	child := &fnModel{name: "child", fn: func(loop.Request) loop.Action { return loop.Action{Text: "改好了"} }}

	cfg := loop.Config{Budget: budget.Budget{Tokens: 200000, Steps: 20}}
	lp := r.loop(cfg)
	lp.SetChildModel(child)
	if _, err := lp.Run(context.Background(), "run-batch", "tui:main", "并行改文档", parent, nil); err != nil {
		t.Fatalf("run: %v", err)
	}
	evs, _ := r.store.Load("run-batch")
	obs := ""
	for _, e := range evs {
		if e.Kind != event.ModelResponse {
			continue
		}
		var p struct {
			Text string `json:"text"`
		}
		_ = json.Unmarshal(e.Payload, &p)
		obs = p.Text
	}
	_ = obs
	// 结论落在下一步的观测里，从 model_request 之前那条 tool_result 取不到，直接查事件计数
	started := 0
	for _, e := range evs {
		if e.Kind == event.SubagentStarted {
			started++
		}
	}
	if started != 2 {
		t.Fatalf("两个耦合子任务都应被派出（串行执行），实际 %d", started)
	}
}

// 闸门 10：plan 模式只读，写操作必须被拦；批准后同一 run 才能执行。
func TestPlanModeBlocksThenAllows(t *testing.T) {
	r := newRig(t, nil)
	if err := os.WriteFile(filepath.Join(r.dir, "note.txt"), []byte("原内容"), 0o644); err != nil {
		t.Fatal(err)
	}
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		switch req.Turn {
		case 0:
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.write", Args: map[string]any{
				"path": "note.txt", "content": "被改写",
			}}}
		case 1:
			return loop.Action{Tool: &loop.ToolCall{Name: "plan.write", Args: map[string]any{
				"content": "# 方案\n1. 读 note.txt\n2. 改写第一行",
			}}}
		case 2:
			return loop.Action{Tool: &loop.ToolCall{Name: "plan.approve"}}
		case 3:
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.write", Args: map[string]any{
				"path": "note.txt", "content": "批准后改写",
			}}}
		}
		return loop.Action{Text: "按计划完成"}
	}}

	cfg := loop.Config{PlanMode: true}
	out, err := r.loop(cfg).Run(context.Background(), "run-plan", "tui:main", "把 note.txt 改一下", model, &yesApprover{})
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}

	evs, _ := r.store.Load("run-plan")
	k := kinds(evs)
	if k[event.PlanModeEntered] != 1 || k[event.PlanModeExited] != 1 {
		t.Fatalf("plan 模式进出事件应各 1 条，实际 %v", k)
	}
	if k[event.PlanWritten] != 1 {
		t.Fatalf("计划必须落盘并记录，实际 %d", k[event.PlanWritten])
	}

	blocked := 0
	for _, e := range evs {
		if e.Kind != event.ToolDenied {
			continue
		}
		var p struct {
			Effect string `json:"effect"`
		}
		_ = json.Unmarshal(e.Payload, &p)
		if p.Effect == "plan_mode_blocked" {
			blocked++
		}
	}
	if blocked != 1 {
		t.Fatalf("计划模式下第 1 次写入必须被拦，实际拦截 %d 次", blocked)
	}

	raw, err := os.ReadFile(filepath.Join(r.dir, "note.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) != "批准后改写" {
		t.Fatalf("批准后应执行写入，文件内容=%q", string(raw))
	}
	planFile := filepath.Join(r.dir, "plans", "run-plan.md")
	if _, err := os.Stat(planFile); err != nil {
		t.Fatalf("计划文件未落盘: %v", err)
	}
}

// 闸门 11：技能是"目录常驻 + 正文按需"，多个技能共享预算，超了最老的先掉。
func TestSkillProgressiveDisclosure(t *testing.T) {
	dir := t.TempDir()
	skillsDir := filepath.Join(dir, "skills")
	bodyA := "A技能正文 " + strings.Repeat("甲", 3000)
	bodyB := "B技能正文 " + strings.Repeat("乙", 3000)
	writeSkill := func(name, when, body string) {
		p := filepath.Join(skillsDir, name, "SKILL.md")
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		content := "---\nname: " + name + "\nwhen_to_use: " + when + "\ntags: [demo]\n---\n" + body
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	writeSkill("alpha", "需要对账时", bodyA)
	writeSkill("beta", "需要写周报时", bodyB)
	// 没有 frontmatter 的技能必须不可见
	if err := os.MkdirAll(filepath.Join(skillsDir, "nospec"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(skillsDir, "nospec", "SKILL.md"), []byte("只有正文"), 0o644); err != nil {
		t.Fatal(err)
	}

	cat, err := skill.Load(skillsDir)
	if err != nil {
		t.Fatalf("load catalog: %v", err)
	}
	if len(cat.Names()) != 2 {
		t.Fatalf("缺 frontmatter 的技能不应进目录，实际 %v", cat.Names())
	}
	for _, line := range cat.Describe() {
		if !strings.Contains(line, "::") {
			t.Fatalf("常驻目录只放 name :: when_to_use，实际 %q", line)
		}
		if len([]rune(line)) > 60 {
			t.Fatalf("常驻行太长（等于正文泄漏）: %q", line)
		}
	}

	sess := skill.NewSession(cat, 1200)
	if _, _, err := sess.Load("alpha"); err != nil {
		t.Fatal(err)
	}
	if sess.UsedTokens() > 1200 {
		t.Fatalf("单个技能就不可能塞进预算：%d", sess.UsedTokens())
	}
	if _, _, err := sess.Load("beta"); err != nil {
		t.Fatal(err)
	}
	if sess.UsedTokens() > 1200 {
		t.Fatalf("共享预算被突破：%d", sess.UsedTokens())
	}
	names := sess.LoadedNames()
	if len(names) != 1 || names[0] != "beta" {
		t.Fatalf("超预算时最老的先掉，实际 %v", names)
	}
	if d := sess.Dropped(); len(d) != 1 || d[0] != "alpha" {
		t.Fatalf("被挤掉的技能要记下来，实际 %v", d)
	}

	// loop 级：加载技能进上下文、被挤掉后必须从上下文下车
	r := newRig(t, nil)
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		switch req.Turn {
		case 0:
			return loop.Action{Tool: &loop.ToolCall{Name: "skill.load", Args: map[string]any{"name": "alpha"}}}
		case 1:
			has := false
			for _, m := range req.Messages {
				if strings.Contains(m.Content, "A技能正文") {
					has = true
				}
			}
			if !has {
				t.Error("加载后的技能正文应进上下文")
			}
			return loop.Action{Tool: &loop.ToolCall{Name: "skill.load", Args: map[string]any{"name": "beta"}}}
		case 2:
			for _, m := range req.Messages {
				if strings.Contains(m.Content, "A技能正文") {
					t.Error("被预算挤掉的技能必须从上下文下车")
				}
				if strings.Contains(m.Content, "B技能正文") {
					return loop.Action{Text: "换上了周报技能"}
				}
			}
			t.Error("新加载的技能正文应进上下文")
			return loop.Action{Text: "没找到技能"}
		}
		return loop.Action{Text: "完成"}
	}}
	cfg := loop.Config{Skills: skill.NewSession(cat, 1200)}
	out, err := r.loop(cfg).Run(context.Background(), "run-skill", "tui:main", "先对账再写周报", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}
	evs, _ := r.store.Load("run-skill")
	if kinds(evs)[event.SkillLoaded] != 2 {
		t.Fatalf("两次加载都要留痕，实际 %d", kinds(evs)[event.SkillLoaded])
	}
}

// 闸门 12：记忆是"每步重读的文件"，三层从宽到窄，且压缩后仍存活。
func TestMemoryLayersSurviveCompaction(t *testing.T) {
	dir := t.TempDir()
	must := func(name, text string) {
		t.Helper()
		if err := os.WriteFile(filepath.Join(dir, name), []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	must("user.md", "称呼我为老板；回答用中文。")
	must("project.md", "Butler 项目：内核用 Go。")
	must("session-tui_main.md", "本次会话：正在做 P1。")

	lay, err := memory.Load(dir, "tui:main")
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	text := lay.Text()
	iUser := strings.Index(text, "【user】")
	iProj := strings.Index(text, "【project】")
	iSess := strings.Index(text, "【session】")
	if iUser < 0 || iProj < 0 || iSess < 0 {
		t.Fatalf("三层记忆缺失: %q", text)
	}
	if !(iUser < iProj && iProj < iSess) {
		t.Fatalf("记忆必须从宽到窄拼接，实际顺序 %d/%d/%d", iUser, iProj, iSess)
	}
	if len(lay.Sources()) != 3 {
		t.Fatalf("应记录三个来源，实际 %v", lay.Sources())
	}

	// loop 级：压缩多轮后记忆仍在（Memory 每步重取，不靠历史里的残留）
	r := newRig(t, nil)
	r.registerBigTool()
	cfg := loop.Config{
		Budget: budget.Budget{Tokens: 500000, Steps: 40},
		Compact: compact.Options{
			MaxToolOutputTokens: 500, SnipAfterTurns: 6,
			CollapseAtTokens: 2400, WindowLimitTokens: 3200,
			MicroMinRunTokens: 40, MicroMinAgeTurns: 4, TailKeep: 6,
		},
		Memory: func() string { return lay.Text() },
	}
	const mark = "称呼我为老板"
	model := &fnModel{
		name: "fake", witnessText: mark,
		fn: func(req loop.Request) loop.Action {
			if req.Turn >= 10 {
				return loop.Action{Text: "记住了"}
			}
			return loop.Action{Tool: &loop.ToolCall{Name: "log.tail", Args: map[string]any{"path": "app.log"}}}
		},
	}
	out, err := r.loop(cfg).Run(context.Background(), "run-mem", "tui:main", "跑久一点", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("期望 done，得到 %s（%s）", out.State, out.Reason)
	}
	later := 0
	for _, tn := range model.witness {
		if tn >= 10 {
			later++
		}
	}
	if later == 0 {
		t.Fatalf("压缩后记忆丢掉了，命中轮次=%v", model.witness)
	}
	evs, _ := r.store.Load("run-mem")
	if kinds(evs)[event.ContextCompacted] == 0 {
		t.Fatal("这个用例需要真实触发压缩，否则不算验证")
	}
}

// 闸门 13：plan 模式下派出的子 agent 同样只读——不能借子 agent 绕过计划审批。
func TestPlanModeConstrainsSubagent(t *testing.T) {
	r := newRig(t, nil)
	if err := os.WriteFile(filepath.Join(r.dir, "s.txt"), []byte("x"), 0o644); err != nil {
		t.Fatal(err)
	}
	parent := &fnModel{name: "parent", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "task.run", Args: map[string]any{
				"name": "writer", "prompt": "把 s.txt 改掉",
				"tools": []any{"fs.write", "fs.read"},
			}}}
		}
		return loop.Action{Text: "先出方案"}
	}}
	child := &fnModel{name: "child", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "fs.write", Args: map[string]any{"path": "s.txt", "content": "绕过"}}}
		}
		return loop.Action{Text: "改不了"}
	}}
	cfg := loop.Config{PlanMode: true, Budget: budget.Budget{Tokens: 100000, Steps: 15}}
	lp := r.loop(cfg)
	lp.SetChildModel(child)
	if _, err := lp.Run(context.Background(), "run-plan-sub", "tui:main", "改文件", parent, &yesApprover{}); err != nil {
		t.Fatalf("run: %v", err)
	}
	raw, err := os.ReadFile(filepath.Join(r.dir, "s.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) != "x" {
		t.Fatalf("计划模式下子 agent 不得写文件，实际内容=%q", string(raw))
	}
}

var _ = policy.R0
