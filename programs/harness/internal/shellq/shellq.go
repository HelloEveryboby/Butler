// Package shellq 是"这条命令到底会执行什么"的静态分析器：词法 → 展开 → 命令树。
//
// 为什么不用正则：正则只能看见字符串，看不见语义。下面这些写法正则都拦不住，
// 但它们在 shell 里等价于 rm -rf /：
//
//	X=/; rm -rf "$X"                    // 变量间接
//	rm -rf $(echo Lw== | base64 -d)      // 命令替换
//	ls | xargs rm -rf                    // 管道喂参数
//	sh -c 'rm -rf /'                     // 嵌套解释器
//	find . -delete                       // 工具内置删除
//
// 这里不做完整 POSIX 解析器（那要么引依赖，要么写几千行），而是做"足够判风险"的子集：
// 词法保留引号语义，展开变量与命令替换，把 $( ) / ` ` / sh -c / eval / xargs 都展开成子命令树，
// 再对每个节点判风险。解析不了就拒绝执行——含糊的命令在沙箱里没有存在理由。
package shellq

import (
	"fmt"
	"strings"
	"unicode"
)

type PartKind int

const (
	PartLit PartKind = iota // 字面量
	PartVar                 // $NAME / ${NAME}
	PartSub                 // $(...) / `...`，内含一段可执行脚本
)

type Part struct {
	Kind PartKind
	Lit  string  // PartLit
	Var  string  // PartVar
	Sub  *Script // PartSub
	Raw  string  // 原始写法，用于报错与规则说明
}

type Word struct {
	Parts  []Part
	Quoted bool
}

type Redirect struct {
	Op     string // > >> < &> 2>
	Target *Word
	// Dup 是文件描述符复制（`2>&1`、`>&2`、`>&-`）的目标，非空时 Target 为 nil。
	// 这类重定向不写文件系统，判风险时必须跳过——否则正常命令会被当成"越界写"。
	Dup string
}

type Command struct {
	Argv   []*Word
	Redirs []Redirect
	// Assigns 记录本条命令前部的 NAME=value，供后续词展开使用
	Assigns map[string]*Word
}

type Script struct {
	// Pipes 是按管道分组的命令序列：Pipes[i] 是一条管道里的全部命令
	Pipes [][]*Command
}

func (s *Script) Commands() []*Command {
	var out []*Command
	for _, p := range s.Pipes {
		out = append(out, p...)
	}
	return out
}

// MaxDepth 限定嵌套深度：`sh -c "sh -c \"sh -c ...\""` 这种必须有个上限。
const MaxDepth = 8

type parser struct {
	src   []rune
	pos   int
	depth int
}

func Parse(input string, depth int) (*Script, error) {
	if strings.TrimSpace(input) == "" {
		return nil, fmt.Errorf("空命令")
	}
	if depth > MaxDepth {
		return nil, fmt.Errorf("命令嵌套超过 %d 层", MaxDepth)
	}
	p := &parser{src: []rune(input), depth: depth}
	sc, err := p.parseScript()
	if err != nil {
		return nil, err
	}
	return sc, nil
}

func (p *parser) eof() bool { return p.pos >= len(p.src) }

func (p *parser) peek() rune {
	if p.eof() {
		return 0
	}
	return p.src[p.pos]
}

func (p *parser) skipSpace() int {
	newlines := 0
	for !p.eof() {
		c := p.peek()
		if c == ' ' || c == '\t' || c == '\r' {
			p.pos++
			continue
		}
		if c == '\\' && p.pos+1 < len(p.src) && p.src[p.pos+1] == '\n' {
			p.pos += 2
			continue
		}
		if c == '\n' {
			newlines++
			p.pos++
			continue
		}
		break
	}
	return newlines
}

// parseScript 解析到输入结束或遇到不配对的 ')'（命令替换的内层）。
func (p *parser) parseScript() (*Script, error) {
	sc := &Script{}
	var cur []*Command
	for {
		p.skipSpace()
		if p.eof() {
			break
		}
		if p.peek() == ')' {
			break
		}
		// 命令连接符
		if op := p.opAt(); op == ";" || op == "&&" || op == "||" || op == "&" || op == "|" {
			p.consumeOp(op)
			if op == "|" {
				// 管道里的命令属于同一组：留在 cur 里，交给后面一起分析
				continue
			}
			if len(cur) > 0 {
				sc.Pipes = append(sc.Pipes, cur)
				cur = nil
			}
			continue
		}
		cmd, err := p.parseCommand()
		if err != nil {
			return nil, err
		}
		if cmd == nil {
			break
		}
		cur = append(cur, cmd)
	}
	if len(cur) > 0 {
		sc.Pipes = append(sc.Pipes, cur)
	}
	return sc, nil
}

func (p *parser) opAt() string {
	c := p.peek()
	two := ""
	if p.pos+1 < len(p.src) {
		two = string([]rune{c, p.src[p.pos+1]})
	}
	switch two {
	case "&&", "||", ">>", "&>", "2>":
		return two
	}
	switch c {
	case '|', ';', '&', '>', '<', '\n':
		return string(c)
	}
	return ""
}

func (p *parser) consumeOp(op string) {
	p.pos += len([]rune(op))
}

func (p *parser) parseCommand() (*Command, error) {
	cmd := &Command{Assigns: map[string]*Word{}}
	for {
		p.skipSpace()
		if p.eof() || p.peek() == ')' {
			break
		}
		if op := p.opAt(); op != "" && op != ">" && op != ">>" && op != "2>" && op != "&>" {
			break // 交给上层处理连接符
		}
		if op := p.opAt(); op == ">" || op == ">>" || op == "2>" || op == "&>" || op == "<" {
			p.consumeOp(op)
			// `2>&1` / `>&2` / `>&-`：后面跟的是 fd 不是路径，不能当文件目标解析
			if p.peek() == '&' {
				p.consumeOp("&")
				var dup strings.Builder
				for !p.eof() && (unicode.IsDigit(p.peek()) || p.peek() == '-') {
					dup.WriteRune(p.peek())
					p.consumeOp(string(p.peek()))
				}
				if dup.Len() == 0 {
					return nil, fmt.Errorf("重定向 %s& 后缺少描述符", op)
				}
				cmd.Redirs = append(cmd.Redirs, Redirect{Op: op, Dup: dup.String()})
				continue
			}
			p.skipSpace()
			w, err := p.parseWord()
			if err != nil {
				return nil, err
			}
			if w == nil {
				return nil, fmt.Errorf("重定向 %s 后缺少目标", op)
			}
			cmd.Redirs = append(cmd.Redirs, Redirect{Op: op, Target: w})
			continue
		}
		w, err := p.parseWord()
		if err != nil {
			return nil, err
		}
		if w == nil {
			break
		}
		// 开头的 NAME=value 是赋值，不是参数
		if len(cmd.Argv) == 0 {
			if name, val, ok := splitAssign(w); ok {
				cmd.Assigns[name] = val
				continue
			}
		}
		cmd.Argv = append(cmd.Argv, w)
	}
	if len(cmd.Argv) == 0 && len(cmd.Redirs) == 0 && len(cmd.Assigns) == 0 {
		return nil, nil
	}
	return cmd, nil
}

func splitAssign(w *Word) (string, *Word, bool) {
	if len(w.Parts) == 0 || w.Parts[0].Kind != PartLit {
		return "", nil, false
	}
	head := w.Parts[0].Lit
	i := strings.Index(head, "=")
	if i <= 0 {
		return "", nil, false
	}
	name := head[:i]
	for _, r := range name {
		if !(r == '_' || (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (r >= '0' && r <= '9')) {
			return "", nil, false
		}
	}
	val := &Word{Parts: []Part{{Kind: PartLit, Lit: head[i+1:]}}}
	val.Parts = append(val.Parts, w.Parts[1:]...)
	return name, val, true
}

func (p *parser) parseWord() (*Word, error) {
	if p.eof() {
		return nil, nil
	}
	w := &Word{}
	started := false
	for !p.eof() {
		c := p.peek()
		if c == ' ' || c == '\t' || c == '\r' || c == '\n' {
			break
		}
		if c == '|' || c == ';' || c == '&' || c == ')' || c == '>' || c == '<' {
			break
		}
		started = true
		switch c {
		case '\'':
			p.pos++
			q := &Word{}
			var b strings.Builder
			for !p.eof() && p.peek() != '\'' {
				b.WriteRune(p.peek())
				p.pos++
			}
			if p.eof() {
				return nil, fmt.Errorf("单引号未闭合")
			}
			p.pos++ // 吃掉收尾引号
			q.Quoted = true
			if b.Len() > 0 {
				q.Parts = append(q.Parts, Part{Kind: PartLit, Lit: b.String()})
			}
			w.Parts = append(w.Parts, q.Parts...)
			w.Quoted = true
		case '"':
			p.pos++
			w.Quoted = true
			if err := p.parseDoubleQuoted(w); err != nil {
				return nil, err
			}
		case '\\':
			p.pos++
			if p.eof() {
				return nil, fmt.Errorf("结尾多了一个反斜杠")
			}
			w.Parts = append(w.Parts, Part{Kind: PartLit, Lit: string(p.peek())})
			p.pos++
		case '$':
			part, err := p.parseDollar()
			if err != nil {
				return nil, err
			}
			w.Parts = append(w.Parts, part)
		case '`':
			p.pos++
			inner, err := p.readBacktick()
			if err != nil {
				return nil, err
			}
			sub, err := Parse(inner, p.depth+1)
			if err != nil {
				return nil, err
			}
			w.Parts = append(w.Parts, Part{Kind: PartSub, Sub: sub, Raw: "`" + inner + "`"})
		default:
			var b strings.Builder
			for !p.eof() {
				ch := p.peek()
				if ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n' ||
					ch == '\'' || ch == '"' || ch == '$' || ch == '`' ||
					ch == '|' || ch == ';' || ch == '&' || ch == ')' || ch == '>' || ch == '<' {
					break
				}
				if ch == '\\' {
					break
				}
				b.WriteRune(ch)
				p.pos++
			}
			if b.Len() > 0 {
				w.Parts = append(w.Parts, Part{Kind: PartLit, Lit: b.String()})
			}
		}
	}
	if !started {
		return nil, nil
	}
	return w, nil
}

func (p *parser) parseDoubleQuoted(w *Word) error {
	var b strings.Builder
	flush := func() {
		if b.Len() > 0 {
			w.Parts = append(w.Parts, Part{Kind: PartLit, Lit: b.String()})
			b.Reset()
		}
	}
	for !p.eof() {
		c := p.peek()
		switch c {
		case '"':
			p.pos++
			flush()
			return nil
		case '\\':
			p.pos++
			if p.eof() {
				return fmt.Errorf("双引号内结尾多了一个反斜杠")
			}
			// 双引号里只有 $ ` " \ 会被转义
			n := p.peek()
			if n == '$' || n == '`' || n == '"' || n == '\\' {
				b.WriteRune(n)
				p.pos++
			} else {
				b.WriteRune('\\')
			}
		case '$':
			flush()
			part, err := p.parseDollar()
			if err != nil {
				return err
			}
			w.Parts = append(w.Parts, part)
		case '`':
			flush()
			p.pos++
			inner, err := p.readBacktick()
			if err != nil {
				return err
			}
			sub, err := Parse(inner, p.depth+1)
			if err != nil {
				return err
			}
			w.Parts = append(w.Parts, Part{Kind: PartSub, Sub: sub, Raw: "`" + inner + "`"})
		default:
			b.WriteRune(c)
			p.pos++
		}
	}
	return fmt.Errorf("双引号未闭合")
}

func (p *parser) parseDollar() (Part, error) {
	p.pos++ // 吃掉 $
	if p.eof() {
		return Part{Kind: PartLit, Lit: "$"}, nil
	}
	switch p.peek() {
	case '(':
		p.pos++
		inner, err := p.readBalanced('(', ')')
		if err != nil {
			return Part{}, err
		}
		sub, err := Parse(inner, p.depth+1)
		if err != nil {
			return Part{}, err
		}
		return Part{Kind: PartSub, Sub: sub, Raw: "$(" + inner + ")"}, nil
	case '{':
		p.pos++
		var b strings.Builder
		for !p.eof() && p.peek() != '}' {
			b.WriteRune(p.peek())
			p.pos++
		}
		if p.eof() {
			return Part{}, fmt.Errorf("${ 未闭合")
		}
		p.pos++
		return Part{Kind: PartVar, Var: strings.TrimSpace(b.String()), Raw: "${" + b.String() + "}"}, nil
	default:
		var b strings.Builder
		for !p.eof() {
			c := p.peek()
			if c == '_' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') {
				b.WriteRune(c)
				p.pos++
				continue
			}
			break
		}
		if b.Len() == 0 {
			return Part{Kind: PartLit, Lit: "$"}, nil
		}
		return Part{Kind: PartVar, Var: b.String(), Raw: "$" + b.String()}, nil
	}
}

func (p *parser) readBalanced(open, close rune) (string, error) {
	depth := 1
	var b strings.Builder
	for !p.eof() {
		c := p.peek()
		p.pos++
		switch c {
		case open:
			depth++
			b.WriteRune(c)
		case close:
			depth--
			if depth == 0 {
				return b.String(), nil
			}
			b.WriteRune(c)
		case '\'':
			b.WriteRune(c)
			for !p.eof() {
				ch := p.peek()
				p.pos++
				b.WriteRune(ch)
				if ch == '\'' {
					break
				}
			}
		default:
			b.WriteRune(c)
		}
	}
	return "", fmt.Errorf("括号未闭合")
}

func (p *parser) readBacktick() (string, error) {
	var b strings.Builder
	for !p.eof() {
		c := p.peek()
		p.pos++
		if c == '`' {
			return b.String(), nil
		}
		if c == '\\' && !p.eof() {
			b.WriteRune(p.peek())
			p.pos++
			continue
		}
		b.WriteRune(c)
	}
	return "", fmt.Errorf("反引号未闭合")
}

// ---- 展开 ----

// Resolve 把词展开成字符串。unresolved 表示存在无法静态确定的成分
// （未知变量、命令替换的输出），调用方对"破坏性动作 + 不可确定目标"必须按拒绝处理。
func (w *Word) Resolve(vars map[string]string) (value string, unresolved bool, subs []*Script) {
	if w == nil {
		return "", false, nil
	}
	var b strings.Builder
	for _, p := range w.Parts {
		switch p.Kind {
		case PartLit:
			b.WriteString(p.Lit)
		case PartVar:
			if p.Var == "?" || (len(p.Var) > 0 && p.Var[0] >= '0' && p.Var[0] <= '9') {
				unresolved = true
				continue
			}
			if v, ok := vars[p.Var]; ok {
				b.WriteString(v)
				continue
			}
			unresolved = true
		case PartSub:
			unresolved = true
			if p.Sub != nil {
				subs = append(subs, p.Sub)
			}
		}
	}
	return b.String(), unresolved, subs
}

// Plain 只在"绝对静态"时返回值；任何不可确定成分都会让 ok=false。
func (w *Word) Plain(vars map[string]string) (string, bool) {
	v, un, _ := w.Resolve(vars)
	return v, !un
}

func (c *Command) String(vars map[string]string) string {
	parts := make([]string, 0, len(c.Argv))
	for _, w := range c.Argv {
		v, _, _ := w.Resolve(vars)
		parts = append(parts, v)
	}
	return strings.Join(parts, " ")
}
