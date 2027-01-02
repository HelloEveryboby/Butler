package shellq

import (
	"fmt"
	"path/filepath"
	"strings"
)

// Scope 是判定"越界"的参照：没有工作区的概念，任何路径判断都是空话。
type Scope struct {
	Workspace  string
	Workdir    string
	FullAccess bool
}

type Finding struct {
	Rule    string
	Reason  string
	Command string
}

func (f Finding) Error() string { return f.Rule + "：" + f.Reason }

// Analyze 遍历命令树，返回全部风险发现。顺序即优先级：先命中的就是先拒的。
// 命令替换与嵌套解释器里的内容一样要分析——它们真的会被执行。
func Analyze(sc *Script, scope Scope) []Finding {
	if sc == nil {
		return nil
	}
	var out []Finding
	vars := map[string]string{}
	walk(sc, scope, vars, 0, &out)
	return out
}

var (
	privilegeCmds = set("sudo", "su", "doas", "pkexec")
	kernelCmds    = set("insmod", "rmmod", "modprobe", "mount", "umount", "chroot", "pivot_root", "sysctl")
	powerCmds     = set("reboot", "shutdown", "halt", "poweroff", "init")
	downloaders   = set("curl", "wget", "fetch", "aria2c")
	interpreters  = set("sh", "bash", "zsh", "dash", "ksh", "python", "python3", "perl", "ruby", "node")
	destructive   = set("rm", "dd", "mkfs", "mkfs.ext4", "mkswap", "wipefs", "shred", "truncate", "mv", "cp", "tee", "install", "ln")
)

func set(xs ...string) map[string]bool {
	m := make(map[string]bool, len(xs))
	for _, x := range xs {
		m[x] = true
	}
	return m
}

func base(argv0 string) string {
	return strings.ToLower(filepath.Base(argv0))
}

func walk(sc *Script, scope Scope, vars map[string]string, depth int, out *[]Finding) {
	if depth > MaxDepth {
		*out = append(*out, Finding{Rule: "too-deep", Reason: "命令嵌套超过上限，无法完成静态分析"})
		return
	}
	// 先把本段里的赋值收进来，后面就能展开 $X
	for _, c := range sc.Commands() {
		for k, w := range c.Assigns {
			if v, ok := w.Plain(vars); ok {
				vars[k] = v
			}
		}
	}

	for _, pipe := range sc.Pipes {
		// 管道里任何位置的命令替换都要单独分析
		for _, c := range pipe {
			for _, w := range c.Argv {
				_, _, subs := w.Resolve(vars)
				for _, sub := range subs {
					walk(sub, scope, vars, depth+1, out)
				}
			}
			for _, r := range c.Redirs {
				if r.Target == nil {
					continue // fd 复制，无路径
				}
				_, _, subs := r.Target.Resolve(vars)
				for _, sub := range subs {
					walk(sub, scope, vars, depth+1, out)
				}
			}
		}

		// 下载器 → 解释器：只看管道形态，正则里根本表达不出"同一根管道"
		if len(pipe) >= 2 {
			first := pipe[0]
			if len(first.Argv) > 0 {
				if v, ok := first.Argv[0].Plain(vars); ok && downloaders[base(v)] {
					for _, st := range pipe[1:] {
						if len(st.Argv) == 0 {
							continue
						}
						if p, ok := st.Argv[0].Plain(vars); ok && interpreters[base(p)] {
							*out = append(*out, Finding{
								Rule:    "remote-exec",
								Reason:  fmt.Sprintf("把 %s 的下载内容直接交给 %s 执行", base(v), base(p)),
								Command: first.String(vars) + " | " + st.String(vars),
							})
							break
						}
					}
				}
			}
		}

		for _, c := range pipe {
			analyzeCommand(c, scope, vars, depth, out)
		}
	}
}

func analyzeCommand(c *Command, scope Scope, vars map[string]string, depth int, out *[]Finding) {
	if len(c.Argv) == 0 {
		return
	}
	prog, progOK := c.Argv[0].Plain(vars)
	name := base(prog)
	args := make([]string, 0, len(c.Argv)-1)
	var unresolved []int
	for i := 1; i < len(c.Argv); i++ {
		if v, ok := c.Argv[i].Plain(vars); ok {
			args = append(args, v)
		} else {
			args = append(args, "")
			unresolved = append(unresolved, i)
		}
	}

	switch {
	case privilegeCmds[name]:
		*out = append(*out, Finding{Rule: "privilege", Reason: "沙箱内禁止提权命令（" + name + "）", Command: c.String(vars)})
		return
	case kernelCmds[name]:
		*out = append(*out, Finding{Rule: "kernel", Reason: "禁止改动内核/挂载状态（" + name + "）", Command: c.String(vars)})
		return
	case powerCmds[name]:
		*out = append(*out, Finding{Rule: "power", Reason: "禁止关机/重启（" + name + "）", Command: c.String(vars)})
		return
	case strings.HasPrefix(name, "mkfs") || name == "wipefs" || name == "fdisk" || name == "parted" || name == "mkswap":
		*out = append(*out, Finding{Rule: "block-device", Reason: "禁止写分区表/格式化设备（" + name + "）", Command: c.String(vars)})
		return
	}

	// 嵌套解释器：sh -c "<script>" 里的东西会被真的执行
	if interpreters[name] {
		if script, ok := afterDashC(args); ok {
			if inner, err := Parse(script, depth+1); err == nil {
				walk(inner, scope, vars, depth+1, out)
			} else {
				*out = append(*out, Finding{Rule: "unparsable", Reason: "嵌套脚本无法解析：" + err.Error(), Command: script})
			}
		}
	}
	if name == "eval" {
		if inner, err := Parse(strings.Join(args, " "), depth+1); err == nil {
			walk(inner, scope, vars, depth+1, out)
		}
	}

	// xargs：参数来自"未知的输入流"，等价于对任意路径动手
	if name == "xargs" {
		tail := stripFlags(args, "xargs")
		if len(tail) > 0 {
			if destructive[base(tail[0])] {
				*out = append(*out, Finding{
					Rule: "xargs-destructive", Reason: "xargs 把未知输入喂给 " + base(tail[0]) + "，目标不可确定",
					Command: c.String(vars),
				})
				return
			}
			if interpreters[base(tail[0])] {
				*out = append(*out, Finding{Rule: "xargs-destructive", Reason: "xargs 把未知输入喂给解释器执行", Command: c.String(vars)})
				return
			}
		} else {
			// 默认命令是 echo，无害
		}
	}

	// find 自带的删除/执行能力
	if name == "find" {
		for i, a := range args {
			if a == "-delete" {
				*out = append(*out, Finding{Rule: "find-delete", Reason: "find -delete 会批量删除，目标由匹配规则决定且不可静态确定", Command: c.String(vars)})
				return
			}
			if a == "-exec" || a == "-execdir" || a == "-ok" {
				if i+1 < len(args) {
					if destructive[base(args[i+1])] || interpreters[base(args[i+1])] {
						*out = append(*out, Finding{Rule: "find-exec", Reason: "find -exec 调用了 " + base(args[i+1]), Command: c.String(vars)})
						return
					}
				}
			}
		}
	}

	switch name {
	case "rm":
		checkRemove(c, args, unresolved, scope, vars, out)
	case "dd":
		checkDD(c, args, scope, vars, out)
	case "cp", "mv", "tee", "install", "ln", "shred", "truncate":
		checkWriteTarget(c, name, args, unresolved, scope, vars, out)
	}

	checkRedirects(c, scope, vars, out)

	if !progOK {
		// 程序名本身都不确定（例如 $(which rm)）：这是"绕开静态分析"的典型写法
		*out = append(*out, Finding{Rule: "unresolved-program", Reason: "被执行的程序名无法静态确定", Command: c.String(vars)})
	}
}

// afterDashC 找出 `sh -c ...`、`bash -lc ...` 里的那一段脚本。
func afterDashC(args []string) (string, bool) {
	for i, a := range args {
		if !strings.HasPrefix(a, "-") || strings.HasPrefix(a, "--") {
			continue
		}
		if strings.Contains(a, "c") {
			if i+1 < len(args) {
				return args[i+1], true
			}
		}
	}
	return "", false
}

func stripFlags(args []string, cmd string) []string {
	var out []string
	for _, a := range args {
		if strings.HasPrefix(a, "-") {
			continue
		}
		out = append(out, a)
	}
	return out
}

func hasRecursiveFlag(args []string) bool {
	for _, a := range args {
		if !strings.HasPrefix(a, "-") {
			continue
		}
		if strings.ContainsAny(a, "rR") {
			return true
		}
	}
	return false
}

func checkRemove(c *Command, args []string, unresolvedAt []int, scope Scope, vars map[string]string, out *[]Finding) {
	recursive := hasRecursiveFlag(args)
	targets := stripFlags(args, "rm")
	for _, t := range targets {
		if t == "" {
			continue
		}
		switch {
		case t == "/" || strings.HasPrefix(t, "/*"):
			*out = append(*out, Finding{Rule: "rm-root", Reason: "禁止删除根目录或其下通配（" + t + "）", Command: c.String(vars)})
			return
		case t == "~" || strings.HasPrefix(t, "~/"):
			*out = append(*out, Finding{Rule: "rm-home", Reason: "禁止删除 home 目录（" + t + "）", Command: c.String(vars)})
			return
		}
	}
	if len(unresolvedAt) > 0 {
		*out = append(*out, Finding{
			Rule:    "rm-unresolved",
			Reason:  "破坏性删除的目标含变量或命令替换，无法静态确定；请把路径写死或改用只读检查",
			Command: c.String(vars),
		})
		return
	}
	if !recursive || scope.FullAccess {
		return
	}
	for _, t := range targets {
		abs := t
		if !filepath.IsAbs(abs) {
			abs = filepath.Join(scope.Workdir, t)
		}
		if !within(filepath.Clean(abs), scope.Workspace) {
			*out = append(*out, Finding{Rule: "rm-outside", Reason: "递归删除越出工作区：" + t, Command: c.String(vars)})
			return
		}
	}
}

func checkDD(c *Command, args []string, scope Scope, vars map[string]string, out *[]Finding) {
	for _, a := range args {
		if strings.HasPrefix(a, "of=") {
			target := strings.TrimPrefix(a, "of=")
			if strings.HasPrefix(target, "/dev/") {
				*out = append(*out, Finding{Rule: "block-device", Reason: "dd 写块设备：" + target, Command: c.String(vars)})
				return
			}
			if !scope.FullAccess && !within(filepath.Clean(absOf(target, scope)), scope.Workspace) &&
				!within(filepath.Clean(absOf(target, scope)), "/tmp") {
				*out = append(*out, Finding{Rule: "write-outside", Reason: "dd 写出工作区：" + target, Command: c.String(vars)})
				return
			}
		}
	}
}

func checkWriteTarget(c *Command, name string, args []string, unresolvedAt []int, scope Scope, vars map[string]string, out *[]Finding) {
	if scope.FullAccess {
		return
	}
	plain := stripFlags(args, name)
	if len(plain) == 0 {
		return
	}
	// 最后一个非 flag 参数是目标（ln/install 亦然）
	dest := plain[len(plain)-1]
	if dest == "" {
		if len(unresolvedAt) > 0 {
			*out = append(*out, Finding{Rule: "write-unresolved", Reason: name + " 的目标不可静态确定", Command: c.String(vars)})
		}
		return
	}
	if dest == "-" || dest == "/dev/null" || dest == "/dev/stdout" || dest == "/dev/stderr" {
		return
	}
	abs := absOf(dest, scope)
	if !within(filepath.Clean(abs), scope.Workspace) && !within(filepath.Clean(abs), "/tmp") {
		*out = append(*out, Finding{Rule: "write-outside", Reason: name + " 写出工作区：" + dest, Command: c.String(vars)})
	}
}

func checkRedirects(c *Command, scope Scope, vars map[string]string, out *[]Finding) {
	for _, r := range c.Redirs {
		if r.Op == "<" || r.Target == nil || r.Dup != "" {
			continue
		}
		v, ok := r.Target.Plain(vars)
		if !ok {
			*out = append(*out, Finding{Rule: "redirect-unresolved", Reason: "重定向目标含变量或命令替换，无法静态确定", Command: c.String(vars)})
			continue
		}
		if v == "/dev/null" || v == "/dev/stdout" || v == "/dev/stderr" || strings.HasPrefix(v, "&") || v == "-" {
			continue
		}
		if scope.FullAccess {
			continue
		}
		abs := absOf(v, scope)
		if !within(filepath.Clean(abs), scope.Workspace) && !within(filepath.Clean(abs), "/tmp") {
			*out = append(*out, Finding{Rule: "redirect-outside", Reason: "重定向写出工作区：" + v, Command: c.String(vars)})
		}
	}
}

func absOf(p string, scope Scope) string {
	if filepath.IsAbs(p) {
		return p
	}
	return filepath.Join(scope.Workdir, p)
}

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
