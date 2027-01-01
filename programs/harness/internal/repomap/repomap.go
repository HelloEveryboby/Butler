// Package repomap 解决"文件一多，模型不知道先看哪个"。
//
// 做法：把仓库建成一张图（Go 的 import 关系、同包文件、文档里提到的文件名），
// 用个性化 PageRank 把"和当前任务相关的文件"排到前面，再按 token 预算渲染成一张地图。
// 关键不在算法新，而在于**排序依据可复现、预算可核算**：同样的仓库同样的 query，
// 两次渲染必须完全一致，否则这份"地图"就成了新的不确定性来源。
package repomap

import (
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type File struct {
	Path    string // 相对仓库根，统一用 / 分隔
	Bytes   int
	Imports []string // Go 的 import path；非 Go 文件为空
	Symbols []string // 顶层函数/类型名
	Refs    []string // 正文里提到的其它文件名（文档之间互相指路）
	Head    string   // 文件开头一段原文（含包注释），用于让中文 query 能落到文件上
}

type Map struct {
	root   string
	files  []File
	rank   map[string]float64
	ranked bool
}

var skipDirs = map[string]bool{
	".git": true, "node_modules": true, "vendor": true, "harness-state": true,
	"golden": true, "dist": true, "build": true,
}

func Build(root string) (*Map, error) {
	m := &Map{root: root, rank: map[string]float64{}}
	err := filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			dot := strings.HasPrefix(d.Name(), ".") && d.Name() != "." && d.Name() != ".."
			if skipDirs[d.Name()] || dot {
				return fs.SkipDir
			}
			return nil
		}
		rel, rerr := filepath.Rel(root, p)
		if rerr != nil {
			return rerr
		}
		rel = filepath.ToSlash(rel)
		ext := strings.ToLower(filepath.Ext(p))
		info, _ := d.Info()
		f := File{Path: rel}
		if info != nil {
			f.Bytes = int(info.Size())
		}
		switch ext {
		case ".go":
			if err := fillGo(p, &f); err != nil {
				return nil // 解析不了的单个文件不该让整张图失败
			}
		case ".md", ".py", ".ts", ".js", ".json", ".yaml", ".yml", ".toml":
			f.Head = headOf(p)
			f.Refs = scanRefs(p)
		default:
			return nil
		}
		m.files = append(m.files, f)
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Slice(m.files, func(i, j int) bool { return m.files[i].Path < m.files[j].Path })
	return m, nil
}

// headOf 取文件开头一段。中文 query 几乎不会出现在路径和符号名里，
// 只能靠包注释/文档开头这段自然语言把 query 落到具体文件上。
func headOf(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	buf := make([]byte, 1200)
	n, _ := f.Read(buf)
	return string(buf[:n])
}

func fillGo(path string, f *File) error {
	fset := token.NewFileSet()
	af, err := parser.ParseFile(fset, path, nil, parser.SkipObjectResolution|parser.ParseComments)
	if err != nil {
		return err
	}
	for _, imp := range af.Imports {
		f.Imports = append(f.Imports, strings.Trim(imp.Path.Value, `"`))
	}
	// Head 只取注释：代码里的字面量（测试里的 query 字符串、日志格式）不是"这个文件在讲什么"，
	// 当成种子会让"谁抄了这句话"永远排第一。
	var b strings.Builder
	for _, cg := range af.Comments {
		b.WriteString(cg.Text())
		b.WriteByte('\n')
		if b.Len() > 1200 {
			break
		}
	}
	f.Head = b.String()

	for _, d := range af.Decls {
		switch dd := d.(type) {
		case *ast.FuncDecl:
			if dd.Name != nil {
				f.Symbols = append(f.Symbols, dd.Name.Name)
			}
		case *ast.GenDecl:
			if dd.Tok != token.TYPE {
				continue
			}
			for _, s := range dd.Specs {
				if ts, ok := s.(*ast.TypeSpec); ok {
					f.Symbols = append(f.Symbols, ts.Name.Name)
				}
			}
		}
	}
	return nil
}

// scanRefs 只取"看起来像本仓库文件名"的串（含 .go/.md 等扩展名），
// 不做全文分析：这一步是为了让文档能指路，而不是让文档参与打分竞赛。
func scanRefs(path string) []string {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	var out []string
	seen := map[string]bool{}
	for _, tok := range strings.FieldsFunc(string(b), func(r rune) bool {
		return r == ' ' || r == '\n' || r == '\t' || r == '`' || r == ')' || r == '(' ||
			r == '"' || r == '\'' || r == ',' || r == ']' || r == '[' || r == ':' || r == '|'
	}) {
		tok = strings.TrimPrefix(tok, "./")
		if hasCodeExt(tok) && !seen[tok] {
			seen[tok] = true
			out = append(out, filepath.ToSlash(tok))
		}
	}
	sort.Strings(out)
	return out
}

func hasCodeExt(s string) bool {
	for _, e := range []string{".go", ".md", ".py", ".ts", ".js", ".json", ".yaml", ".yml", ".toml"} {
		if strings.HasSuffix(s, e) && len(s) > len(e) {
			return true
		}
	}
	return false
}

// Rank 用个性化 PageRank 排序：seeds 命中的文件是"传送焦点"，
// 没命中任何文件时退化为均匀分布（等价于普通 PageRank，仍然可用）。
func (m *Map) Rank(seeds string) {
	const d = 0.85
	const iters = 24

	idx := map[string]int{}
	for i, f := range m.files {
		idx[f.Path] = i
	}
	n := len(m.files)
	if n == 0 {
		return
	}

	// 边：Go 按 import 指到目录里的文件；同包文件互相连；文档按引用连
	adj := make([][]int, n)
	addEdge := func(from, to int) {
		if from == to || to < 0 || to >= n {
			return
		}
		for _, e := range adj[from] {
			if e == to {
				return
			}
		}
		adj[from] = append(adj[from], to)
	}
	dirFiles := map[string][]int{}
	for i, f := range m.files {
		dirFiles[filepath.ToSlash(filepath.Dir(f.Path))] = append(dirFiles[filepath.ToSlash(filepath.Dir(f.Path))], i)
	}
	for i, f := range m.files {
		for _, imp := range f.Imports {
			for _, suffix := range importDirs(imp) {
				for _, j := range dirFiles[suffix] {
					addEdge(i, j)
					addEdge(j, i) // 双向：被依赖的文件也值得看（改接口要先读调用方）
				}
			}
		}
		if strings.HasSuffix(f.Path, ".go") {
			dir := filepath.ToSlash(filepath.Dir(f.Path))
			for _, j := range dirFiles[dir] {
				addEdge(i, j)
			}
		}
		for _, r := range f.Refs {
			if j, ok := idx[r]; ok {
				addEdge(i, j)
			}
		}
	}

	// 传送向量
	tele := make([]float64, n)
	seed := make([]float64, n)
	q := strings.ToLower(seeds)
	terms := splitTerms(q)

	// 先算词的文件频率：像"实现"这种到处都有的词必须自动降权，
	// 否则真正的种子（"计划"只出现在少数文件）会被噪声稀释到看不见。
	df := map[string]int{}
	texts := make([]string, n)
	for i, f := range m.files {
		texts[i] = strings.ToLower(f.Path + " " + strings.Join(f.Symbols, " ") + " " + f.Head)
		for _, t := range terms {
			if strings.Contains(texts[i], t) {
				df[t]++
			}
		}
	}

	total := 0.0
	for i, f := range m.files {
		pathText := strings.ToLower(f.Path)
		sum := 0.0
		for _, t := range terms {
			if df[t] == 0 || !strings.Contains(texts[i], t) {
				continue
			}
			idf := math.Log(1 + float64(n)/float64(df[t]))
			w := idf
			if strings.Contains(pathText, t) {
				w += idf // 出现在路径里最可信：路径就是它的名字
			}
			sum += w
		}
		// 角色权重：问"某功能怎么做"时，源码"就是"它，测试只是"描述"它，文档只是"提到"它。
		// 不给这个权重，任何在注释里引用了 query 原话的测试文件都会排到实现前面。
		sum *= roleWeight(f.Path)
		seed[i] = sum
		tele[i] = sum
		total += sum
	}
	if total == 0 {
		for i := range tele {
			tele[i] = 1
		}
		total = float64(n)
	}
	for i := range tele {
		tele[i] /= total
	}
	maxSeed := 0.0
	for _, v := range seed {
		if v > maxSeed {
			maxSeed = v
		}
	}
	if maxSeed > 0 {
		for i := range seed {
			seed[i] /= maxSeed // 按最大值归一，相对关系不变，避免被"词多"的文件稀释
		}
	}

	r := make([]float64, n)
	for i := range r {
		r[i] = 1 / float64(n)
	}
	next := make([]float64, n)
	for it := 0; it < iters; it++ {
		for i := range next {
			next[i] = 0
		}
		dangling := 0.0
		for i := 0; i < n; i++ {
			if len(adj[i]) == 0 {
				dangling += r[i]
				continue
			}
			share := r[i] / float64(len(adj[i]))
			for _, j := range adj[i] {
				next[j] += share
			}
		}
		for i := 0; i < n; i++ {
			next[i] = (1-d)*tele[i] + d*(next[i]+dangling*tele[i])
		}
		copy(r, next)
	}

	// 结构分与命中分必须同时进最终分数：只按结构排，中心度高的老文件会永远压住新写的模块；
	// 只按命中排，又会丢掉"改这行得先看谁调用它"这类地形信息。
	m.ranked = true
	m.rank = map[string]float64{}
	for i, f := range m.files {
		m.rank[f.Path] = r[i] + 0.6*seed[i]
	}
}

func roleWeight(path string) float64 {
	switch {
	case strings.HasSuffix(path, "_test.go"):
		return 0.4
	case strings.HasSuffix(path, ".md"):
		return 0.3
	case strings.HasSuffix(path, ".go"):
		return 1.0
	default:
		return 0.6
	}
}

func importDirs(imp string) []string {
	parts := strings.Split(imp, "/")
	var out []string
	for k := 2; k <= len(parts) && k <= 4; k++ {
		out = append(out, strings.Join(parts[len(parts)-k:], "/"))
	}
	// 也试"去掉 module 前缀后的完整相对路径"
	for i := range parts {
		if parts[i] == "internal" || parts[i] == "cmd" || parts[i] == "pkg" {
			out = append(out, strings.Join(parts[i:], "/"))
			break
		}
	}
	return out
}

// splitTerms 把 query 拆成可落到文件上的词：英文按词，中文补相邻双字。
// 中文整句几乎不会原样出现在正文里（"计划模式" vs 注释里的"计划"），
// 补双字才能让 query 真正落到文件头部那段自然语言上。
func splitTerms(s string) []string {
	fields := strings.FieldsFunc(s, func(r rune) bool {
		return r == ' ' || r == ',' || r == '、' || r == '/' || r == '.'
	})
	var out []string
	seen := map[string]bool{}
	push := func(t string) {
		if t == "" || seen[t] {
			return
		}
		seen[t] = true
		out = append(out, t)
	}
	for _, f := range fields {
		r := []rune(f)
		if len(r) < 2 {
			continue
		}
		push(f)
		if hasHan(f) {
			for i := 0; i+1 < len(r); i++ {
				push(string(r[i : i+2]))
			}
		}
	}
	return out
}

func hasHan(s string) bool {
	for _, r := range s {
		if r >= 0x4E00 && r <= 0x9FFF {
			return true
		}
	}
	return false
}

// Top 返回排名最高的 k 个文件（按分数降序，同分按路径定序）。
// 没有显式 Rank 过时按"无种子"排一次：宁可给一份全局地图，也不要静悄悄返回未排序结果。
func (m *Map) Top(k int) []File {
	if !m.ranked {
		m.Rank("")
	}
	type kv struct {
		f File
		s float64
	}
	list := make([]kv, 0, len(m.files))
	for _, f := range m.files {
		list = append(list, kv{f, m.rank[f.Path]})
	}
	sort.SliceStable(list, func(i, j int) bool {
		if list[i].s != list[j].s {
			return list[i].s > list[j].s
		}
		return list[i].f.Path < list[j].f.Path
	})
	if k > 0 && len(list) > k {
		list = list[:k]
	}
	out := make([]File, 0, len(list))
	for _, e := range list {
		out = append(out, e.f)
	}
	return out
}

// Render 把地图渲染成"路径 + 主要符号"的形式，按 token 预算截断。
// 只给路径和符号、不给代码：地图的作用是让模型知道"去哪儿看"，不是把代码塞进上下文。
func (m *Map) Render(budgetTokens int, seeds string) string {
	if budgetTokens <= 0 {
		budgetTokens = 200
	}
	m.Rank(seeds)
	var b strings.Builder
	used := 0
	for _, f := range m.Top(0) {
		syms := f.Symbols
		const maxSyms = 6
		if len(syms) > maxSyms {
			syms = syms[:maxSyms]
		}
		line := f.Path
		if len(syms) > 0 {
			line += ": " + strings.Join(syms, ",")
		}
		cost := estTokens(line) + 1
		if used+cost > budgetTokens {
			break
		}
		b.WriteString(line)
		b.WriteString("\n")
		used += cost
	}
	return b.String()
}

func estTokens(s string) int {
	return len([]rune(s))/4 + 1
}

// Files 返回全部文件（已按路径排序），供外部统计。
func (m *Map) Files() []File { return append([]File{}, m.files...) }
