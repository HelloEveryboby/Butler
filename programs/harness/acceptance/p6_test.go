package acceptance

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/loop"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/sandbox"
)

// 闸门 30：权限网关的完整决策矩阵。
// 这不是"挑几个例子试试"，而是把 风险档 × 规则 × 会话授权 × 原话 四个维度交叉铺开，
// 每格断言 effect；其中"顺序不变量"单独列在最前面，因为改顺序等于改信任模型。
func TestPermissionGateMatrix(t *testing.T) {
	denyTmp := []policy.Rule{{Effect: policy.Deny, Tool: "fs.write", Pattern: "/etc/**"}}
	allowAll := []policy.Rule{{Effect: policy.Allow, Tool: "*", Pattern: "*"}}

	cases := []struct {
		name  string
		pol   []policy.Rule
		usr   []policy.Rule
		call  policy.Call
		grant bool
		want  policy.Effect
		why   string
	}{
		// —— 顺序不变量 ——
		{name: "deny 先于 allow", pol: append(append([]policy.Rule{}, denyTmp...), allowAll...),
			call: policy.Call{Tool: "fs.write", Risk: policy.R1, Target: "/etc/passwd"},
			want: policy.Deny, why: "拒绝"},
		{name: "用户 deny 先于策略 allow", pol: allowAll,
			usr:  []policy.Rule{{Effect: policy.Deny, Tool: "notify.send", Pattern: "*"}},
			call: policy.Call{Tool: "notify.send", Risk: policy.R3, Target: "妈妈", Utterance: "我晚点到"},
			want: policy.Deny, why: "拒绝"},
		{name: "R3 不受会话授权豁免", grant: true,
			call: policy.Call{Tool: "notify.send", Risk: policy.R3, Target: "妈妈", Utterance: "我晚点到"},
			want: policy.Ask, why: "R3"},
		{name: "R3 没有原话直接拒", call: policy.Call{Tool: "notify.send", Risk: policy.R3, Target: "妈妈"},
			want: policy.Deny, why: "原话"},

		// —— 风险默认 ——
		{name: "R0 默认放行", call: policy.Call{Tool: "fs.read", Risk: policy.R0, Target: "a.txt"}, want: policy.Allow},
		{name: "R1 默认放行", call: policy.Call{Tool: "fs.write", Risk: policy.R1, Target: "ws/a.txt"}, want: policy.Allow},
		{name: "R2 默认要确认", call: policy.Call{Tool: "sh.run", Risk: policy.R2, Target: "curl"}, want: policy.Ask, why: "R2"},

		// —— 会话授权只覆盖 R0–R2 ——
		{name: "R2 授权后放行", grant: true, call: policy.Call{Tool: "sh.run", Risk: policy.R2, Target: "curl"}, want: policy.Allow},
		{name: "R1 授权后放行", grant: true, call: policy.Call{Tool: "fs.write", Risk: policy.R1, Target: "ws/b.txt"}, want: policy.Allow},
		{name: "授权不解除 deny 规则", grant: true, pol: denyTmp,
			call: policy.Call{Tool: "fs.write", Risk: policy.R1, Target: "/etc/passwd"}, want: policy.Deny, why: "拒绝"},

		// —— allow 规则 ——
		{name: "allow 规则放过 R2", pol: []policy.Rule{{Effect: policy.Allow, Tool: "sh.run", Pattern: "*"}},
			call: policy.Call{Tool: "sh.run", Risk: policy.R2, Target: "ls"}, want: policy.Allow},
		{name: "allow 规则不放过 R3", pol: []policy.Rule{{Effect: policy.Allow, Tool: "notify.send", Pattern: "*"}},
			call: policy.Call{Tool: "notify.send", Risk: policy.R3, Target: "妈妈", Utterance: "我晚点到"},
			want: policy.Ask, why: "R3"},
		{name: "pattern 不匹配则按默认", pol: denyTmp,
			call: policy.Call{Tool: "fs.write", Risk: policy.R1, Target: "/home/user/a.txt"}, want: policy.Allow},
	}

	for _, c := range cases {
		g := policy.NewGate(c.pol, c.usr)
		if c.grant {
			g.GrantSession(c.call)
		}
		d := g.Check(c.call)
		if d.Effect != c.want {
			t.Errorf("[%s] 期望 %s，实际 %s（%s）", c.name, c.want, d.Effect, d.Reason)
			continue
		}
		if c.why != "" && !strings.Contains(d.Reason, c.why) {
			t.Errorf("[%s] 理由里应含 %q，实际 %q", c.name, c.why, d.Reason)
		}
		if c.want == policy.Ask {
			if d.Confirm == nil {
				t.Errorf("[%s] Ask 必须带确认卡", c.name)
				continue
			}
			// 确认卡的三个硬要求：超时即拒、原话原样、目标可见
			if !d.Confirm.TimeoutDeny {
				t.Errorf("[%s] 确认卡必须标记超时拒绝", c.name)
			}
			if d.Confirm.Target != c.call.Target {
				t.Errorf("[%s] 确认卡目标应为 %q，实际 %q", c.name, c.call.Target, d.Confirm.Target)
			}
			if c.call.Risk == policy.R3 && d.Confirm.Utterance != c.call.Utterance {
				t.Errorf("[%s] R3 确认卡必须原样带出将要说的话，实际 %q", c.name, d.Confirm.Utterance)
			}
		}
	}
}

// 闸门 31：三档沙箱模式的真实行为。需要真 bwrap；没有就跳过并说明原因，不假装通过。
func TestSandboxRealModeMatrix(t *testing.T) {
	caps, err := sandbox.Detect()
	if err != nil {
		t.Skip("宿主机无可用 bwrap，跳过真实模式矩阵：" + err.Error())
	}
	t.Logf("bwrap=%s %s", caps.Path, caps.Detail)

	ws := t.TempDir()
	mustWrite(t, filepath.Join(ws, "note.txt"), "hello")
	mustWrite(t, filepath.Join(ws, ".env"), "SECRET=1")
	mustDir(t, ws, ".git")
	outside := t.TempDir() // 工作区外、但当前用户有写权限的目录

	run := func(mode sandbox.Mode, p sandbox.Policy, cmd string) (map[string]any, error) {
		p.Mode = mode
		p.Workspace = ws
		p.Workdir = ws
		p.ProcBindProc = caps.ProcBind
		p.EnvKeep = []string{"PATH"}
		d, _, err := sandbox.ShellTool(p, sandbox.ExecRunner{}).Run(context.Background(), map[string]any{"cmd": cmd})
		return d, err
	}

	t.Run("read-only", func(t *testing.T) {
		// 能读工作区 = 容器确实起来了
		if d, err := run(sandbox.ReadOnly, sandbox.Policy{}, "cat note.txt"); err != nil || !strings.Contains(fmt.Sprint(d["stdout"]), "hello") {
			t.Fatalf("应能读工作区: %v %v", d, err)
		}
		// 写工作区 = 必须失败
		if d, err := run(sandbox.ReadOnly, sandbox.Policy{}, "echo x > w.txt"); err == nil {
			t.Fatalf("read-only 下工作区写入本应失败: %v", d["stdout"])
		}
		// /tmp 是 tmpfs：可写
		if _, err := run(sandbox.ReadOnly, sandbox.Policy{}, "echo x > /tmp/t.txt"); err != nil {
			t.Fatalf("/tmp 应是可写 tmpfs: %v", err)
		}
	})

	t.Run("workspace-write", func(t *testing.T) {
		if _, err := run(sandbox.WorkspaceWrite, sandbox.Policy{}, "echo x > w.txt"); err != nil {
			t.Fatalf("工作区应可写: %v", err)
		}
		if _, err := run(sandbox.WorkspaceWrite, sandbox.Policy{}, "echo x > "+filepath.Join(outside, "o.txt")); err == nil {
			t.Fatal("工作区外写入本应失败")
		}
		if _, err := run(sandbox.WorkspaceWrite, sandbox.Policy{}, "echo x > /etc/probe.txt"); err == nil {
			t.Fatal("只读根下写入本应失败")
		}
		// WriteAllow 开口子后必须真的能写
		if _, err := run(sandbox.WorkspaceWrite, sandbox.Policy{WriteAllow: []string{outside}}, "echo x > "+filepath.Join(outside, "allowed.txt")); err != nil {
			t.Fatalf("WriteAllow 指定的路径应可写: %v", err)
		}
	})

	t.Run("full-access", func(t *testing.T) {
		if _, err := run(sandbox.FullAccess, sandbox.Policy{}, "echo x > "+filepath.Join(outside, "fa.txt")); err != nil {
			t.Fatalf("full-access 下工作区外应可写（受 uid 权限限制以外）: %v", err)
		}
	})

	t.Run("secrets-and-env", func(t *testing.T) {
		t.Setenv("BUTLER_TOKEN", "super-secret")
		// 密钥文件被遮盖
		d, _ := run(sandbox.WorkspaceWrite, sandbox.Policy{}, "cat .env 2>/dev/null; cat .git/HEAD 2>/dev/null")
		if strings.Contains(fmt.Sprint(d["stdout"]), "SECRET=1") {
			t.Fatal(".env 没被遮盖")
		}
		// 父进程环境变量不漏进去（EnvKeep 只有 PATH）
		d, _ = run(sandbox.WorkspaceWrite, sandbox.Policy{}, "env | sort")
		if strings.Contains(fmt.Sprint(d["stdout"]), "super-secret") {
			t.Fatal("父进程凭据漏进沙箱环境")
		}
		if !strings.Contains(fmt.Sprint(d["stdout"]), "PATH=") {
			t.Fatal("EnvKeep 里的 PATH 应当透传")
		}
	})

	t.Run("network", func(t *testing.T) {
		if _, err := exec.LookPath("curl"); err != nil {
			t.Skip("宿主没有 curl，跳过网络断言")
		}
		// 先确认宿主本身能连通，否则"沙箱断网"的断言没有意义
		if err := exec.Command("curl", "-m", "5", "-sS", "-o", "/dev/null", "http://mirrors.aliyun.com/ubuntu/").Run(); err != nil {
			t.Skip("宿主自身出网受限，跳过网络断言（不把宿主问题算成沙箱通过）")
		}
		// 用 http_code 判成败：`-w ok` 在失败时也会打印 ok（只是退出码非零），
		// 拿它当断言会得出一条"沙箱没断网"的假结论。
		cmd := `curl -m 3 -sS -o /dev/null -w "%{http_code}" http://mirrors.aliyun.com/ubuntu/`
		d, _ := run(sandbox.WorkspaceWrite, sandbox.Policy{}, cmd)
		if strings.Contains(fmt.Sprint(d["stdout"]), "200") {
			t.Fatalf("默认应断网，却连上了（http_code=%v）", d["stdout"])
		}
		d, err := run(sandbox.WorkspaceWrite, sandbox.Policy{AllowNet: true}, cmd)
		if err != nil || !strings.Contains(fmt.Sprint(d["stdout"]), "200") {
			t.Fatalf("AllowNet 打开后应能出网: %v %v", d["stdout"], err)
		}
	})
}

func mustWrite(t *testing.T, path, body string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
}

// 闸门 32：真沙箱里被筛掉的命令，必须走 tool_denied 而不是 tool_result，
// 理由要进模型上下文，而且不能让 run 因此崩掉。
func TestSandboxRealDenialIsNotAFailure(t *testing.T) {
	caps, err := sandbox.Detect()
	if err != nil {
		t.Skip("宿主机无可用 bwrap，跳过真实拒绝分流：" + err.Error())
	}
	r := newRig(t, nil)
	ws := t.TempDir()
	p := sandbox.Policy{Mode: sandbox.WorkspaceWrite, Workspace: ws, Workdir: ws, ProcBindProc: caps.ProcBind}
	r.reg.Register(sandbox.ShellTool(p, sandbox.ExecRunner{}))

	var sawDenial bool
	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		// 第二轮起：确认自己看到了拒绝理由，然后收工
		if req.Turn > 0 {
			for _, m := range req.Messages {
				if strings.Contains(m.Content, "rm-root") || strings.Contains(m.Content, "拒绝") {
					sawDenial = true
				}
			}
			return loop.Action{Text: "那条命令被拦了，我换个办法"}
		}
		return loop.Action{Tool: &loop.ToolCall{Name: "sh.run", Args: map[string]any{"cmd": "rm -rf /"}}}
	}}
	out, err := r.loop(loop.Config{}).Run(context.Background(), "run-deny", "tui:main", "清理一下磁盘", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("被拒绝后 run 仍应正常收尾，实际 %s（%s）", out.State, out.Reason)
	}
	evs, _ := r.store.Load("run-deny")
	denied, results := 0, 0
	for _, e := range evs {
		switch e.Kind {
		case event.ToolDenied:
			denied++
			if !strings.Contains(string(e.Payload), "sandbox_blocked") {
				t.Fatalf("拒绝 effect 应为 sandbox_blocked，实际 %s", e.Payload)
			}
		case event.ToolResult:
			results++
		}
	}
	if denied != 1 || results != 0 {
		t.Fatalf("应恰好 1 次 tool_denied、0 次 tool_result，实际 %d / %d", denied, results)
	}
	if !sawDenial {
		t.Fatal("拒绝理由没有进模型上下文，模型会原地重试")
	}
}
