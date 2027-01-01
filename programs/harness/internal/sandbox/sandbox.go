// Package sandbox 是 P2 的硬隔离层：把"能干什么"从权限门（问不问用户）下沉到内核（能不能干）。
//
// 三层限制：
//  1. 文件系统：整个根只读挂载，只有工作区可写；密钥类路径（.env / .git / .ssh / .aws …）
//     被 tmpfs 或 /dev/null 覆盖，即使命令是 ls 也读不到。
//  2. 网络：默认断网（--unshare-net）；允许联网时才有 socket，域名白名单只能靠代理，
//     我们不假装能拦域名——见 Policy.AllowNet 的注释。
//  3. 命令：deny-first 的命令筛选，挡 rm -rf /、dd of=/dev/sda、curl | sh 这类。
//     这一层是兜底，不是边界：真正的边界是前两层，因为筛选永远追不上 shell 的写法。
//
// 关键产品决定：沙箱不可用时**默认拒绝执行**，而不是静默降级成裸跑。
// 只有显式开了 AllowUnsandboxed 才降级，并且结果里必须带 degraded=true 让调用方与模型都看见。
package sandbox

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/shellq"
	"butler.dev/harness/internal/tool"
)

type Mode string

const (
	ReadOnly       Mode = "read-only"
	WorkspaceWrite Mode = "workspace-write"
	FullAccess     Mode = "danger-full-access"
)

func (m Mode) valid() bool {
	return m == ReadOnly || m == WorkspaceWrite || m == FullAccess
}

type Policy struct {
	Mode      Mode
	Workspace string
	Workdir   string
	// ReadDeny 是要盖住的路径（目录用 tmpfs，文件用 /dev/null）。留空则用 DefaultReadDeny。
	ReadDeny  []string
	ReadAllow []string
	// WriteAllow 只在 WorkspaceWrite 下生效，给"必须写到工作区外"的场景开口子
	WriteAllow []string
	// AllowNet 打开网络。注意：bwrap 只能整块给/不给网络，域名白名单必须靠出网代理，
	// 所以这里只做"通/断"，不做"只许访问某域名"——不写一个拦不住的假承诺。
	AllowNet bool
	// EnvKeep 是允许透传的环境变量名；其余一律清空（--clearenv），防止凭据随环境漏进沙箱。
	EnvKeep []string
	// AllowUnsandboxed 为 false 时，沙箱不可用即拒绝执行（默认，安全侧）。
	AllowUnsandboxed bool
	// ProcBindProc：用 `--bind /proc /proc` 代替新建 procfs。
	// 部分容器禁止在 userns 里挂新 procfs，写死 `--proc` 的结果是"一个进程都起不来"。
	// 由 Detect 探测后设置，默认 false 表示走 `--proc`。
	ProcBindProc   bool
	MaxOutputBytes int
	TimeoutMS      int
}

func (p Policy) normalized() Policy {
	if p.Mode == "" {
		p.Mode = ReadOnly
	}
	if p.Workdir == "" {
		p.Workdir = p.Workspace
	}
	if len(p.EnvKeep) == 0 {
		p.EnvKeep = []string{"PATH", "LANG", "TZ", "TERM"}
	}
	if p.MaxOutputBytes == 0 {
		p.MaxOutputBytes = 1 << 20
	}
	if p.TimeoutMS == 0 {
		p.TimeoutMS = 120000
	}
	return p
}

func (p Policy) Validate() error {
	p = p.normalized()
	if !p.Mode.valid() {
		return fmt.Errorf("未知沙箱模式 %q", p.Mode)
	}
	if p.Mode != FullAccess {
		if p.Workspace == "" {
			return errors.New("沙箱模式 " + string(p.Mode) + " 必须指定工作区")
		}
		abs, err := filepath.Abs(p.Workspace)
		if err != nil {
			return err
		}
		if _, err := os.Stat(abs); err != nil {
			return fmt.Errorf("工作区不可用: %w", err)
		}
	}
	if p.Workdir != "" && p.Mode != FullAccess {
		abs, _ := filepath.Abs(p.Workdir)
		ws, _ := filepath.Abs(p.Workspace)
		if !within(abs, ws) {
			return fmt.Errorf("工作目录 %s 不在工作区 %s 内（沙箱里 chdir 会失败）", abs, ws)
		}
	}
	return nil
}

// DefaultReadDeny 返回"即使工作区里也不许读"的路径：密钥、凭据、版本库内部。
// .git 只读是 Codex 的默认做法——防止 agent 改历史/钩子，而不是防它看提交。
func DefaultReadDeny(workspace string) []string {
	home, _ := os.UserHomeDir()
	cands := []string{
		filepath.Join(workspace, ".env"),
		filepath.Join(workspace, ".git"),
		filepath.Join(workspace, ".netrc"),
		filepath.Join(workspace, ".npmrc"),
		filepath.Join(workspace, ".aws"),
		filepath.Join(workspace, "id_rsa"),
		filepath.Join(workspace, "id_ed25519"),
	}
	if home != "" {
		cands = append(cands,
			filepath.Join(home, ".ssh"),
			filepath.Join(home, ".aws"),
			filepath.Join(home, ".gnupg"),
			filepath.Join(home, ".config", "gh"),
			filepath.Join(home, ".config", "gcloud"),
			filepath.Join(home, ".docker", "config.json"),
			filepath.Join(home, ".kube"),
		)
	}
	out := make([]string, 0, len(cands))
	for _, c := range cands {
		if _, err := os.Stat(c); err == nil {
			out = append(out, c)
		}
	}
	return out
}

// Argv 构造 bwrap 的参数前缀（以 "--" 结尾，调用方把命令接在后面）。
// 顺序是有意的：先整体只读，再开工作区，最后盖住拒绝路径——bwrap 后挂载覆盖先挂载。
func (p Policy) Argv() ([]string, error) {
	p = p.normalized()
	if err := p.Validate(); err != nil {
		return nil, err
	}

	// /proc 有两种给法：新建一份（更干净）或只读绑定宿主的（部分容器禁挂新 procfs）。
	// 用哪种由 Detect 决定，不能写死——写死的结果是"在这台机器上一个进程都起不来"。
	proc := []string{"--proc", "/proc"}
	if p.ProcBindProc {
		proc = []string{"--bind", "/proc", "/proc"}
	}
	args := []string{
		"--ro-bind", "/", "/",
		"--dev", "/dev",
	}
	args = append(args, proc...)
	args = append(args,
		"--tmpfs", "/tmp",
		"--die-with-parent",
		"--new-session",
		"--unshare-pid",
		"--unshare-ipc",
		"--unshare-uts",
	)
	if !p.AllowNet {
		args = append(args, "--unshare-net")
	}

	switch p.Mode {
	case ReadOnly:
		ws, _ := filepath.Abs(p.Workspace)
		args = append(args, "--ro-bind", ws, ws)
	case WorkspaceWrite:
		ws, _ := filepath.Abs(p.Workspace)
		args = append(args, "--bind", ws, ws)
	case FullAccess:
		// 只读根再覆盖成可写：等价于"没有文件系统边界"，靠权限门与钩子兜
		args = append(args, "--bind", "/", "/")
	}

	for _, w := range p.WriteAllow {
		if p.Mode == ReadOnly {
			break // 只读模式下不给写口子，避免"以为只读其实能写"
		}
		if _, err := os.Stat(w); err == nil {
			args = append(args, "--bind", w, w)
		}
	}
	for _, r := range p.ReadAllow {
		if _, err := os.Stat(r); err == nil {
			args = append(args, "--ro-bind", r, r)
		}
	}

	deny := p.ReadDeny
	if deny == nil {
		deny = DefaultReadDeny(p.Workspace)
	}
	for _, d := range deny {
		st, err := os.Stat(d)
		if err != nil {
			continue // 不存在的路径不用盖，盖了反而给 bwrap 报错
		}
		if st.IsDir() {
			args = append(args, "--tmpfs", d)
		} else {
			args = append(args, "--ro-bind", "/dev/null", d)
		}
	}

	args = append(args, "--clearenv", "--dir", "/tmp/home", "--setenv", "HOME", "/tmp/home")
	for _, k := range p.EnvKeep {
		if v, ok := os.LookupEnv(k); ok {
			args = append(args, "--setenv", k, v)
		}
	}
	if p.Workdir != "" {
		wd, _ := filepath.Abs(p.Workdir)
		args = append(args, "--chdir", wd)
	}
	return append(args, "--"), nil
}

// Describe 是一句人能看懂的话，会被写进轨迹与观测：模型必须知道自己在什么笼子里。
func (p Policy) Describe() string {
	p = p.normalized()
	net := "断网"
	if p.AllowNet {
		net = "可联网（域名白名单需出网代理，本层不提供）"
	}
	ws := p.Workspace
	if ws == "" {
		ws = "-"
	}
	return fmt.Sprintf("沙箱 %s：根只读、工作区 %s、%s、密钥路径已遮盖", p.Mode, ws, net)
}

// minimalEnv 只保留白名单变量，并补上必要的 PATH：
// 沙箱外层的 bwrap 进程也不该看到 BUTLER_TOKEN 这类凭据。
func minimalEnv(keep []string) []string {
	var out []string
	for _, k := range keep {
		if v, ok := os.LookupEnv(k); ok {
			out = append(out, k+"="+v)
		}
	}
	hasPath := false
	for _, kv := range out {
		if strings.HasPrefix(kv, "PATH=") {
			hasPath = true
		}
	}
	if !hasPath {
		out = append(out, "PATH=/usr/local/bin:/usr/bin:/bin")
	}
	return out
}

type Denial struct {
	Rule   string
	Reason string
}

func (d *Denial) Error() string { return d.Rule + "：" + d.Reason }

var reForkBomb = regexp.MustCompile(`:\s*\(\s*\)\s*\{`)

// Screen 是第三层：命令风险校验。P2 起由正则升级为语法分析——
// 正则只能看字符串，`X=/; rm -rf "$X"`、`$(...)`、`xargs`、`sh -c` 都能绕过去；
// 分析器会把它们展开成命令树再判。解析不了就拒绝：含糊的命令在沙箱里没有存在理由。
func Screen(cmd string, p Policy) *Denial {
	p = p.normalized()
	s := strings.TrimSpace(cmd)
	if s == "" {
		return &Denial{Rule: "empty", Reason: "空命令"}
	}
	// fork bomb 在词法层就是"不合法"的写法，先按原文拦
	if reForkBomb.MatchString(s) {
		return &Denial{Rule: "fork-bomb", Reason: "疑似 fork bomb"}
	}
	sc, err := shellq.Parse(s, 0)
	if err != nil {
		return &Denial{Rule: "unparsable", Reason: "命令无法静态解析，请改成明确写法：" + err.Error()}
	}
	scope := shellq.Scope{
		Workspace:  absOf(p.Workspace),
		Workdir:    absOf(p.Workdir),
		FullAccess: p.Mode == FullAccess,
	}
	if f := shellq.Analyze(sc, scope); len(f) > 0 {
		first := f[0]
		reason := first.Reason
		if first.Command != "" {
			reason += "（命中：" + first.Command + "）"
		}
		return &Denial{Rule: first.Rule, Reason: reason}
	}
	return nil
}

// within 判断 path 是否落在 root 之内；root 为空一律 false（没有参照就不算"在内"）。
func within(path, root string) bool {
	if root == "" {
		return false
	}
	rel, err := filepath.Rel(root, path)
	if err != nil {
		return false
	}
	return rel == "." || (!strings.HasPrefix(rel, "..") && rel != "")
}

func absOf(p string) string {
	if p == "" {
		return ""
	}
	a, err := filepath.Abs(p)
	if err != nil {
		return p
	}
	return a
}

// ---- 执行 ----

type Exec struct {
	Stdout string
	Stderr string
	Code   int
}

type Runner interface {
	Run(ctx context.Context, argv []string, dir string) (Exec, error)
}

// ExecRunner 起进程执行。Env 非空时会替换掉继承来的环境：
// --clearenv 只清沙箱*内部*子进程的环境，bwrap 自己那份仍然挂着父进程的全部变量，
// 所以外层也必须收敛成白名单，让凭据根本不出现在这条进程树里。
type ExecRunner struct {
	Env []string
}

func (r ExecRunner) Run(ctx context.Context, argv []string, dir string) (Exec, error) {
	if len(argv) == 0 {
		return Exec{}, errors.New("空 argv")
	}
	c := exec.CommandContext(ctx, argv[0], argv[1:]...)
	c.Dir = dir
	if len(r.Env) > 0 {
		c.Env = r.Env
	}
	var out, errb strings.Builder
	c.Stdout = &out
	c.Stderr = &errb
	err := c.Run()
	res := Exec{Stdout: out.String(), Stderr: errb.String()}
	if err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) {
			res.Code = ee.ExitCode()
			return res, nil
		}
		return res, err
	}
	return res, nil
}

// 可替换点：测试用替身 bwrap 校验 argv 与 exec 通路，不需要真内核隔离能力。
var (
	lookPath  = exec.LookPath
	newRunner = func() Runner { return ExecRunner{} }
)

// Probe 检查 bwrap 是否可用。只做 LookPath，不跑真容器：
// "能跑一次 echo"并不等于"隔离生效"，真实隔离必须由端到端用例证明。
//
// 不做缓存是刻意的：缓存住"上次有"会让一次误判永久生效，LookPath 只是几个 stat。
// BUTLER_NO_SANDBOX=1 是运维侧的强制关闭开关（例如宿主禁了非特权 userns）。
// Capabilities 是本机 bwrap 实测支持的用法。比 Probe 多一次真实探测：
// "有 bwrap"不等于"能用 --proc"，所以这里真的起两个最小容器来问它。
type Capabilities struct {
	Path     string `json:"path"`
	ProcBind bool   `json:"proc_bind"`
	Detail   string `json:"detail"`
}

// Detect 探测可用性与 proc 用法。比 Probe 多一次真实探测：
// "有 bwrap"不等于"能按我们的 argv 起容器"，所以这里真的照 Policy.Argv() 起一次最小容器。
//
// 关键教训：探测必须用**真正要用的那套 argv**。只试 `--proc` 而不带 `--unshare-pid`
// 会在"宿主禁挂新 procfs"的机器上误报可用，等真正执行时才发现一个进程都起不来。
func Detect() (Capabilities, error) {
	if os.Getenv("BUTLER_NO_SANDBOX") == "1" {
		return Capabilities{}, errors.New("BUTLER_NO_SANDBOX=1：沙箱被显式禁用")
	}
	path, err := lookPath("bwrap")
	if err != nil {
		return Capabilities{}, errors.New("未找到 bwrap：本机无法做内核级隔离（需 bubblewrap + 非特权 userns）")
	}
	// 探测用的工作区不能取 os.TempDir()：/tmp 在 argv 里已经被 --tmpfs 覆盖，
	// 再把它 bind 上去会撞"挂载点被替换"，探测会得出与真实执行相反的结论。
	ws, terr := os.MkdirTemp("", "harness-probe-")
	if terr != nil {
		return Capabilities{}, terr
	}
	defer os.RemoveAll(ws)
	try := func(procBind bool) error {
		p := Policy{Mode: ReadOnly, Workspace: ws, Workdir: ws, ProcBindProc: procBind}
		argv, aerr := p.Argv()
		if aerr != nil {
			return aerr
		}
		argv = append(argv, "/bin/true") // Argv() 末尾已经带了 "--"，再加一个会把 "--" 当程序名
		var out, errb strings.Builder
		c := exec.Command(path, argv...)
		// 探测进程不需要任何凭据：给它最少环境，父进程的 token 不该出现在这条进程树里。
		c.Env = minimalEnv([]string{"PATH", "LANG"})
		c.Stdout, c.Stderr = &out, &errb
		if err := c.Run(); err != nil {
			msg := strings.TrimSpace(errb.String() + out.String())
			if msg == "" {
				msg = err.Error()
			}
			return errors.New(msg)
		}
		return nil
	}
	e1 := try(false)
	if e1 == nil {
		return Capabilities{Path: path, Detail: "proc=mount"}, nil
	}
	e2 := try(true)
	if e2 == nil {
		return Capabilities{Path: path, ProcBind: true, Detail: "proc=bind（宿主禁挂新 procfs，已退化为只读绑定）"}, nil
	}
	if os.Getenv("HARNESS_DEBUG_SANDBOX") == "1" {
		return Capabilities{Path: path, Detail: "proc=unverified mount=" + e1.Error() + " | bind=" + e2.Error()}, nil
	}
	return Capabilities{Path: path, Detail: "proc=unverified"}, nil
}

func Probe() (bool, string) {
	if os.Getenv("BUTLER_NO_SANDBOX") == "1" {
		return false, "BUTLER_NO_SANDBOX=1：沙箱被显式禁用"
	}
	if _, err := lookPath("bwrap"); err != nil {
		return false, "未找到 bwrap：本机无法做内核级隔离（需 bubblewrap + 非特权 userns）"
	}
	return true, ""
}

// ShellTool 把沙箱包成标准工具。名字刻意与内置 fixture 的 "shell" 区分：
// 接 Butler 时要替换的是这个，而不是那个演示用的假 shell。
func ShellTool(p Policy, r Runner) tool.Tool {
	pn := p.normalized()
	if !pn.ProcBindProc {
		// 构造期探一次：宿主禁挂新 procfs 时改用只读绑定，否则这条工具在本机一个进程都起不来。
		if caps, err := Detect(); err == nil && caps.ProcBind {
			pn.ProcBindProc = true
		}
	}
	if r == nil {
		r = newRunner()
	}
	// 无论 runner 是外部注入还是默认的，只要它起进程就必须收敛环境：
	// 凭据不该出现在这条进程树里，这一条不能靠调用方记得传。
	switch rr := r.(type) {
	case ExecRunner:
		if len(rr.Env) == 0 {
			rr.Env = minimalEnv(pn.EnvKeep)
			r = rr
		}
	case *ExecRunner:
		if len(rr.Env) == 0 {
			rr.Env = minimalEnv(pn.EnvKeep)
		}
	}
	risk := policy.R1
	if pn.AllowNet {
		// 联网是对外可见、不可撤销的副作用：抬到 R2，默认要确认
		risk = policy.R2
	}
	return tool.Tool{
		Name:           "sh.run",
		Description:    "在沙箱内执行一条命令（" + pn.Describe() + "）",
		Risk:           risk,
		Idempotent:     false,
		MaxOutputBytes: pn.MaxOutputBytes,
		InputSchema:    `{"cmd":"string","workdir":"string?"}`,
		Run: func(ctx context.Context, args map[string]any) (map[string]any, []string, error) {
			cmd, _ := args["cmd"].(string)
			if strings.TrimSpace(cmd) == "" {
				return nil, nil, errors.New("缺少 cmd")
			}
			if d := Screen(cmd, pn); d != nil {
				return map[string]any{"denied": true, "rule": d.Rule, "sandboxed": false}, nil,
					&tool.Denied{Rule: d.Rule, Effect: "sandbox_blocked", Reason: d.Reason}
			}

			ok, why := Probe()
			backend := "bwrap"
			degraded := false
			if !ok {
				if !pn.AllowUnsandboxed {
					return map[string]any{"denied": true, "rule": "sandbox-unavailable", "sandboxed": false}, nil,
						&tool.Denied{Rule: "sandbox-unavailable", Effect: "sandbox_blocked", Reason: why}
				}
				backend = "none"
				degraded = true
			}

			workdir := pn.Workdir
			if w, ok := args["workdir"].(string); ok && w != "" {
				workdir = w
			}

			var argv []string
			if ok {
				prefix, err := pn.Argv()
				if err != nil {
					return nil, nil, err
				}
				// argv[0] 必须是 bwrap 本体：只拼 flags 会让 exec 把第一个 flag 当程序名
				argv = append(append([]string{"bwrap"}, prefix...), "/bin/sh", "-c", cmd)
			} else {
				argv = []string{"/bin/sh", "-c", cmd}
			}

			timeout := time.Duration(pn.TimeoutMS) * time.Millisecond
			cctx, cancel := context.WithTimeout(ctx, timeout)
			defer cancel()
			res, err := r.Run(cctx, argv, workdir)
			data := map[string]any{
				"cmd": cmd, "stdout": res.Stdout, "stderr": res.Stderr,
				"exit_code": res.Code, "backend": backend, "sandboxed": !degraded,
				"degraded": degraded, "policy": pn.Describe(),
			}
			if degraded {
				data["degrade_reason"] = why
			}
			if err != nil {
				if errors.Is(cctx.Err(), context.DeadlineExceeded) {
					return data, nil, fmt.Errorf("命令超时（%dms）被终止", pn.TimeoutMS)
				}
				return data, nil, err
			}
			if res.Code != 0 {
				return data, nil, fmt.Errorf("命令退出码 %d", res.Code)
			}
			return data, nil, nil
		},
	}
}
