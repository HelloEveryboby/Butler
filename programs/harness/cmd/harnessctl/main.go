// harnessctl 是 P0 内核的最小可跑入口：演示"同一次 run 被外部驱动 / 回放 / 分叉 / 回退"。
// 真实 Butler 里这一层由 gateway 调用，CLI 只是验证手段。
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"

	"butler.dev/harness/internal/budget"
	"butler.dev/harness/internal/compact"
	"butler.dev/harness/internal/eval"
	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/hook"
	"butler.dev/harness/internal/loop"
	"butler.dev/harness/internal/memory"
	"butler.dev/harness/internal/plan"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/repomap"
	"butler.dev/harness/internal/sandbox"
	"butler.dev/harness/internal/session"
	"butler.dev/harness/internal/skill"
	"butler.dev/harness/internal/tool"
	"butler.dev/harness/internal/toolret"
)

func main() {
	if len(os.Args) < 2 {
		usage()
		os.Exit(2)
	}
	cmd := os.Args[1]
	fs := flag.NewFlagSet(cmd, flag.ExitOnError)
	root := fs.String("root", "harness-state", "状态目录（sessions / plans / artifacts 都在这里）")
	sessionKey := fs.String("session", "tui:main", "会话键，决定哪些消息串行")
	prompt := fs.String("prompt", "列一下工作目录，然后告诉我结果", "用户请求")
	runID := fs.String("run", "", "runID（缺省时自动生成）")
	at := fs.Int64("at", 0, "fork 的起始 seq")
	to := fs.Int64("to", 0, "rewind 的目标 seq")
	dir := fs.String("dir", ".", "地图扫描的仓库根目录")
	budget := fs.Int("budget", 200, "地图的 token 预算")
	ws := fs.String("ws", "", "沙箱工作区（缺省用当前目录）")
	// P1 开关
	planMode := fs.Bool("plan-mode", false, "以计划模式启动（只研究不改，plan.approve 后才执行）")
	skillsDir := fs.String("skills", "", "技能目录（<dir>/<name>/SKILL.md），启用渐进披露")
	memoryDir := fs.String("memory", "", "记忆目录（user.md / project.md / session-<key>.md）")
	useHooks := fs.Bool("hooks", false, "启用示例钩子：拦截 rm -rf、给 fs.read 打标")
	yes := fs.Bool("yes", false, "自动批准确认卡（演示用；真实环境由人点）")
	script := fs.String("script", "p0", "脚本模型：p0=读目录 / p1=写计划→批准→落文件 / p2=技能+子agent")
	// sandbox 子命令
	cmdStr := fs.String("cmd", "", "要执行的一条命令（sandbox 子命令用）")
	mode := fs.String("mode", "workspace-write", "沙箱模式：read-only / workspace-write / danger-full-access")
	netAllow := fs.Bool("net", false, "允许沙箱联网（默认断网）")
	unsafe := fs.Bool("unsafe", false, "允许沙箱不可用时降级裸跑（默认拒绝执行）")
	writeGolden := fs.Bool("write", false, "eval 子命令：写出基准文件而不是比对")
	if perr := fs.Parse(os.Args[2:]); perr != nil {
		fmt.Fprintln(os.Stderr, "参数错误:", perr)
		os.Exit(2)
	}

	opts := runOpts{
		planMode: *planMode, skillsDir: *skillsDir, memoryDir: *memoryDir,
		hooks: *useHooks, yes: *yes, script: *script,
	}

	var err error
	switch cmd {
	case "run":
		err = cmdRun(*root, *sessionKey, *prompt, *runID, opts)
	case "resume":
		err = cmdResume(*root, *runID)
	case "replay":
		err = cmdReplay(*root, *runID)
	case "fork":
		err = cmdFork(*root, *runID, *at)
	case "rewind":
		err = cmdRewind(*root, *runID, *to)
	case "sandbox":
		err = cmdSandbox(*ws, *cmdStr, *mode, *netAllow, *unsafe)
	case "eval":
		err = cmdEval(*root, *runID, *writeGolden)
	case "tools":
		err = cmdTools(*root, *cmdStr)
	case "map":
		err = cmdMap(*dir, *prompt, *budget)
	case "list":
		err = cmdList(*root)
	case "help", "-h", "--help":
		usage()
	default:
		usage()
		os.Exit(2)
	}
	if err != nil {
		// 拒绝执行不是"程序出错"，但脚本必须能区分"跑了"和"没跑"：退出码 3
		if errors.Is(err, errRefused) {
			os.Exit(3)
		}
		fmt.Fprintln(os.Stderr, "错误:", err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Fprint(os.Stderr, `harnessctl — Butler harness 内核（P0 闭环 + P1 钩子/技能/计划模式/子 agent）

用法:
  harnessctl run    --root DIR [--session KEY] [--prompt VAL] [--run ID]
                    [--plan-mode] [--skills DIR] [--memory DIR] [--hooks] [--yes] [--script p0|p1|p2]
  harnessctl resume --root DIR --run ID
  harnessctl replay --root DIR --run ID
  harnessctl fork   --root DIR --run ID --at SEQ
  harnessctl rewind --root DIR --run ID --to SEQ
  harnessctl list   --root DIR
  harnessctl eval    --root DIR --run ID [--write]
  harnessctl sandbox --cmd "ls" [--mode read-only|workspace-write|danger-full-access] [--net] [--unsafe]

沙箱默认"不可用即拒绝执行"：本机没装 bwrap 时会直接拒绝，而不是偷偷裸跑。
`)
}

// runOpts 是 P1 的开关集合：CLI 只是把它们翻译成 loop.Config。
type runOpts struct {
	planMode  bool
	skillsDir string
	memoryDir string
	hooks     bool
	yes       bool
	script    string
}

type rig struct {
	store *session.Store
	bus   *event.Bus
	gate  *policy.Gate
	reg   *tool.Registry
	plans *plan.Store
}

func openRig(root string) (*rig, error) {
	st, err := session.Open(root)
	if err != nil {
		return nil, err
	}
	reg := tool.NewRegistry(tool.NewArtifactStore(filepath.Join(root, "artifacts")))
	for _, t := range tool.Builtins(root) {
		reg.Register(t)
	}
	return &rig{
		store: st,
		bus:   event.NewBus(),
		// 策略示例：任何路径含 .env 的读取一律拒绝，deny 优先于一切 allow
		gate: policy.NewGate([]policy.Rule{
			{Effect: policy.Deny, Tool: "fs.read", Pattern: ".env", Scope: policy.ScopePolicy},
		}, nil),
		reg:   reg,
		plans: plan.NewStore(filepath.Join(root, "plans")),
	}, nil
}

func (r *rig) loop(cfg loop.Config) *loop.Loop {
	if cfg.Budget.Steps == 0 {
		cfg.Budget = budget.Default()
	}
	if cfg.Compact == (compact.Options{}) {
		cfg.Compact = compact.DefaultOptions()
	}
	return loop.New(cfg, r.store, r.bus, r.gate, r.reg, r.plans)
}

// buildConfig 把 CLI 开关翻成内核配置；任一钩子/技能目录缺失都只是少一个能力，不阻塞 run。
func buildConfig(opts runOpts, sessionKey string) loop.Config {
	cfg := loop.Config{Budget: budget.Default(), Compact: compact.DefaultOptions(), PlanMode: opts.planMode}

	if opts.hooks {
		h := hook.New()
		h.Add(hook.Hook{
			Name: "deny-rm-rf", Point: hook.PreTool, Match: "shell",
			Fn: func(_ context.Context, in hook.Input) (hook.Output, error) {
				cmd, _ := in.Args["cmd"].(string)
				if strings.Contains(cmd, "rm -rf") || strings.Contains(cmd, "mkfs") {
					return hook.Output{Block: true, Reason: "钩子 deny-rm-rf：破坏性命令必须人工在场，自动化不许执行"}, nil
				}
				return hook.Output{}, nil
			},
		})
		h.Add(hook.Hook{
			Name: "stamp-read", Point: hook.PostTool, Match: "fs.read",
			Fn: func(_ context.Context, _ hook.Input) (hook.Output, error) {
				return hook.Output{Context: "来源=本地工作区（未联网）"}, nil
			},
		})
		cfg.Hooks = h
	}

	if opts.skillsDir != "" {
		if cat, err := skill.Load(opts.skillsDir); err == nil {
			cfg.Skills = skill.NewSession(cat, 1200)
		} else {
			fmt.Fprintln(os.Stderr, "技能目录不可用（忽略）:", err)
		}
	}

	if opts.memoryDir != "" {
		lay, err := memory.Load(opts.memoryDir, sessionKey)
		if err != nil {
			fmt.Fprintln(os.Stderr, "记忆目录不可用（忽略）:", err)
		} else {
			// 每步重取：用户手改记忆立刻生效，压缩也不会把它吃掉
			cfg.Memory = func() string { return lay.Text() }
			fmt.Fprintln(os.Stderr, "记忆层:", strings.Join(lay.Sources(), " → "))
		}
	}
	return cfg
}

// autoApprover 演示"人点了同意"；真实 Butler 里这一层是确认卡 + 超时默认拒绝。
type autoApprover struct{}

func (autoApprover) Ask(_ context.Context, c policy.Confirm) (bool, error) {
	fmt.Fprintf(os.Stderr, "[确认卡] %s 可撤销=%v 超时拒绝=%v 原话=%q\n",
		c.Target, c.Reversible, c.TimeoutDeny, c.Utterance)
	return true, nil
}

type demoModel struct{ n int }

func (m *demoModel) Name() string { return "demo-scripted" }

func (m *demoModel) Next(_ context.Context, req loop.Request) (loop.Action, error) {
	m.n++
	if m.n == 1 {
		return loop.Action{
			Text: "先看一下工作目录",
			Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "ls -la"}},
		}, nil
	}
	return loop.Action{Text: "已完成：工作目录已读取，没有异常文件"}, nil
}

// p1Model 演示计划模式的三段式：先写计划 → 请批准 → 批准后落文件。
// 这也顺带证明"计划必须先落盘"，否则压缩后模型会忘了自己要干什么。
type p1Model struct{ n int }

func (m *p1Model) Name() string { return "demo-p1" }

func (m *p1Model) Next(_ context.Context, req loop.Request) (loop.Action, error) {
	m.n++
	switch m.n {
	case 1:
		return loop.Action{
			Text: "先出方案，不动文件",
			Tool: &loop.ToolCall{Name: "plan.write", Args: map[string]any{
				"content": "# 方案\n1. 读工作目录\n2. 在 result.txt 里记录文件数量\n",
			}},
		}, nil
	case 2:
		return loop.Action{Text: "计划已成文，请批准", Tool: &loop.ToolCall{Name: "plan.approve"}}, nil
	case 3:
		return loop.Action{
			Text: "按计划读目录",
			Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "ls -1"}},
		}, nil
	}
	return loop.Action{Text: "已按批准的计划完成：目录已读取"}, nil
}

// p2Model 演示"技能渐进披露 + 子 agent 只回 summary"。
// 子 agent 拿到的只有 shell 白名单，主上下文只收到一句摘要。
type p2Model struct{ n int }

func (m *p2Model) Name() string { return "demo-p2" }

func (m *p2Model) Next(_ context.Context, _ loop.Request) (loop.Action, error) {
	m.n++
	switch m.n {
	case 1:
		return loop.Action{
			Text: "先看有没有现成的侦察技能",
			Tool: &loop.ToolCall{Name: "skill.load", Args: map[string]any{"name": "recon"}},
		}, nil
	case 2:
		return loop.Action{
			Text: "派一个只读侦察子 agent",
			Tool: &loop.ToolCall{Name: "task.run", Args: map[string]any{
				"name": "scout", "prompt": "统计当前目录顶层文件数并汇报",
				"tools": []any{"shell"}, "summary_tokens": 80,
			}},
		}, nil
	}
	return loop.Action{Text: "侦察完成，结论已收到"}, nil
}

// scoutModel 是子 agent 的模型：按 turn 走，不靠内部计数，避免多次复用时串味。
type scoutModel struct{}

func (scoutModel) Name() string { return "demo-scout" }

func (scoutModel) Next(_ context.Context, req loop.Request) (loop.Action, error) {
	if req.Turn == 0 {
		return loop.Action{
			Text: "数一下",
			Tool: &loop.ToolCall{Name: "shell", Args: map[string]any{"cmd": "ls -1 | wc -l"}},
		}, nil
	}
	return loop.Action{Text: "顶层共 21 个文件，其中 3 个是构建产物，无异常。"}, nil
}

func cmdRun(root, sessionKey, prompt, runID string, opts runOpts) error {
	r, err := openRig(root)
	if err != nil {
		return err
	}
	if runID == "" {
		runID = session.NewRunID()
	}
	var model loop.Model = &demoModel{}
	switch opts.script {
	case "p1":
		model = &p1Model{}
	case "p2":
		model = &p2Model{}
	}
	var ap loop.Approver
	if opts.yes {
		ap = autoApprover{}
	}
	lp := r.loop(buildConfig(opts, sessionKey))
	if opts.script == "p2" {
		lp.SetChildModel(scoutModel{})
	}
	out, err := lp.Run(context.Background(), runID, sessionKey, prompt, model, ap)
	if err != nil {
		return err
	}
	fmt.Printf("runID: %s  状态: %s  steps: %d  tokens: %d  plan_mode: %v  子agent: %d  钩子: %d\n",
		out.RunID, out.State, out.Steps, out.Usage.Tokens, out.PlanMode, out.Subagents, out.HooksRan)
	if out.Answer != "" {
		fmt.Println("回答:", out.Answer)
	}
	if len(out.CompactionLayers) > 0 {
		fmt.Println("压缩层:", strings.Join(out.CompactionLayers, " → "))
	}
	fmt.Printf("轨迹: %s\n", filepath.Join(root, "sessions"))
	return nil
}

func cmdResume(root, runID string) error {
	r, err := openRig(root)
	if err != nil {
		return err
	}
	out, err := r.loop(loop.Config{Budget: budget.Default(), Compact: compact.DefaultOptions()}).Resume(context.Background(), runID, &demoModel{}, nil)
	if err != nil {
		return err
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	return nil
}

func cmdReplay(root, runID string) error {
	st, err := session.Open(root)
	if err != nil {
		return err
	}
	evs, err := st.Load(runID)
	if err != nil {
		return err
	}
	for _, e := range evs {
		payload := string(e.Payload)
		if len(payload) > 160 {
			payload = payload[:160] + "…"
		}
		fmt.Printf("%3d %-20s %-8s %s\n", e.Seq, e.Kind, e.StepID, payload)
	}
	return nil
}

func cmdFork(root, runID string, at int64) error {
	st, err := session.Open(root)
	if err != nil {
		return err
	}
	newID, err := st.Fork(runID, at)
	if err != nil {
		return err
	}
	fmt.Println("新分支:", newID)
	return nil
}

func cmdRewind(root, runID string, to int64) error {
	st, err := session.Open(root)
	if err != nil {
		return err
	}
	res, err := st.Rewind(runID, to)
	if err != nil {
		return err
	}
	b, _ := json.MarshalIndent(res, "", "  ")
	fmt.Println(string(b))
	return nil
}

var errRefused = errors.New("命令被拒绝执行")

// cmdEval 对一次已有 run 做行为骨架比对：--write 生成基准，否则和基准逐行比。
// cmdTools 只做"检索检验"：给定一句人话，看候选收敛把哪些工具挑出来。
// 这一层不做任何业务判断，纯粹把筛选结果摊开给人看，便于调描述与别名。
func cmdTools(root, query string) error {
	_ = root
	docs := demoCatalog()
	ix := toolret.Build(docs)
	hits := ix.TopK(query, 6)
	kept, saved := ix.CostSaved(hits, docs)
	fmt.Printf("查询：%s\n候选（%d 个）：\n", query, len(hits))
	for _, h := range hits {
		score := fmt.Sprintf("%.3f", h.Score)
		if math.IsInf(h.Score, 1) {
			score = "常驻"
		}
		fmt.Printf("  %-14s %-6s  %s\n", h.Doc.ID, score, h.Doc.Text)
	}
	fmt.Printf("schema token：收敛后 %d，全量 %d，省下 %d\n", kept, kept+saved, saved)
	return nil
}

// demoCatalog 是"给 Butler 用的工具清单样例"：描述按用户话术写，别名收同义说法。
func demoCatalog() []toolret.Doc {
	return []toolret.Doc{
		{ID: "fs.read", Text: "看某个文件里写了什么", Tags: []string{"读取"}, Aliases: []string{"看文件", "打开文件"}, Always: true, Cost: 40},
		{ID: "fs.write", Text: "把内容写进文件", Tags: []string{"写入"}, Aliases: []string{"写文件", "保存"}, Always: true, Cost: 40},
		{ID: "log.tail", Text: "看日志最后几行，排查报错", Tags: []string{"日志"}, Aliases: []string{"日志", "报错", "崩了"}, Cost: 40},
		{ID: "calendar.add", Text: "安排一个会议或约会", Tags: []string{"日程"}, Aliases: []string{"开会", "加个会", "定个时间"}, Cost: 40},
		{ID: "music.play", Text: "放首歌", Tags: []string{"音乐"}, Aliases: []string{"放歌", "来一首"}, Cost: 40},
		{ID: "map.route", Text: "从 A 到 B 怎么走、要多久", Tags: []string{"路线"}, Aliases: []string{"怎么走", "导航"}, Cost: 40},
		{ID: "bill.summary", Text: "这个月花了多少钱、花在哪", Tags: []string{"账单"}, Aliases: []string{"花了多少", "支出"}, Cost: 40},
		{ID: "notify.send", Text: "给联系人发消息，要原话", Tags: []string{"消息"}, Aliases: []string{"发消息", "转告"}, Cost: 40},
		{ID: "shell", Text: "在沙箱里跑一条命令", Tags: []string{"命令"}, Aliases: []string{"跑命令", "终端"}, Cost: 40},
	}
}

// cmdMap 打印按相关度排序的仓库地图：回答"该从哪个文件看起"。
func cmdMap(dir, seeds string, budget int) error {
	m, err := repomap.Build(dir)
	if err != nil {
		return err
	}
	fmt.Print(m.Render(budget, seeds))
	return nil
}

func cmdEval(root, runID string, write bool) error {
	if runID == "" {
		return fmt.Errorf("必须给 --run（先 run 一次再来 eval）")
	}
	st, err := session.Open(root)
	if err != nil {
		return err
	}
	evs, err := st.Load(runID)
	if err != nil {
		return err
	}
	if len(evs) == 0 {
		return fmt.Errorf("run %s 没有任何事件", runID)
	}
	story := eval.StoryOf(evs)
	golden := filepath.Join(root, "golden", runID+".golden")
	if write {
		if err := os.MkdirAll(filepath.Dir(golden), 0o755); err != nil {
			return err
		}
		if err := eval.WriteGolden(golden, story); err != nil {
			return err
		}
		fmt.Printf("已写出基准 %s（%d 行）\n", golden, len(story.Lines))
		return nil
	}
	if err := eval.Compare(golden, story); err != nil {
		return err
	}
	fmt.Printf("行为骨架与基准一致（%d 行）✓\n", len(story.Lines))
	return nil
}

// cmdSandbox 是 P2 的唯一入口：先如实报"这台机器有没有真隔离能力"，再决定跑不跑。
func cmdSandbox(ws, cmd, mode string, allowNet, unsafe bool) error {
	if strings.TrimSpace(cmd) == "" {
		return fmt.Errorf("必须给 --cmd")
	}
	wd, err := os.Getwd()
	if err != nil {
		return err
	}
	if ws != "" {
		if wd, err = filepath.Abs(ws); err != nil {
			return err
		}
	}
	p := sandbox.Policy{
		Mode:             sandbox.Mode(mode),
		Workspace:        wd,
		Workdir:          wd,
		AllowNet:         allowNet,
		AllowUnsandboxed: unsafe,
	}
	if err := p.Validate(); err != nil {
		return err
	}
	caps, cerr := sandbox.Detect()
	fmt.Printf("策略: %s\n", p.Describe())
	if cerr == nil {
		if caps.ProcBind {
			p.ProcBindProc = true
		}
		fmt.Printf("隔离后端: bwrap %s（内核级：只读根 + 隔离网络 + 独立 PID/IPC/UTS 命名空间；%s）\n", caps.Path, caps.Detail)
	} else {
		fmt.Println("隔离后端: 无 —", cerr)
	}
	d, _, rerr := sandbox.ShellTool(p, nil).Run(context.Background(), map[string]any{"cmd": cmd})
	b, _ := json.MarshalIndent(d, "", "  ")
	fmt.Println(string(b))
	if rerr != nil {
		var denied *tool.Denied
		if errors.As(rerr, &denied) {
			fmt.Fprintf(os.Stderr, "拒绝执行（%s）：%s\n", denied.EffectName(), denied.Error())
			return errRefused
		}
		return rerr
	}
	return nil
}

func cmdList(root string) error {
	st, err := session.Open(root)
	if err != nil {
		return err
	}
	ids, err := st.List()
	if err != nil {
		return err
	}
	for _, id := range ids {
		fmt.Println(id)
	}
	return nil
}
