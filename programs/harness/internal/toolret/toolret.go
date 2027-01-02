// Package toolret 解决的是"工具一多就选错、而且 schema 常驻吃预算"这对矛盾。
//
// 做法不是让算法替模型选工具（那是第二个真相源），而是把**候选集收敛**：
// 每轮只把与当前任务相关的 top-k 工具 schema 送进上下文，核心工具永远在场。
// 判据是可测的：recall@k（该用的工具有没有进候选）与常驻 token 省了多少。
//
// 中文没有空格，这里用"单字 + 相邻双字"做词项，不引词典也不引分词库；
// 双字能表达"日志/读取/文件"这类真实意图，单字兜住短的、口语的说法。
package toolret

import (
	"math"
	"sort"
	"strings"
	"unicode"
)

type Doc struct {
	ID   string   `json:"id"`
	Text string   `json:"text"` // 描述、参数名、使用场景
	Tags []string `json:"tags"`
	// Aliases 是用户可能说出来的同义说法（"开会"/"排个会"），按权重 2 计入词项。
	// 检索质量主要取决于这里写得全不全，而不是算法多花哨：
	// 用户说"明天下午三点加个会"，工具描述里若只有"创建日程"，再好的排序也匹配不上。
	Aliases []string `json:"aliases"`
	Always  bool     `json:"always"` // 核心工具：任何 query 都带上（否则模型会"没工具可用"）
	// Cost 是该工具的 schema 常驻 token，用于报告省了多少
	Cost int `json:"cost"`
}

type Hit struct {
	Doc   Doc
	Score float64
}

type Index struct {
	docs  []Doc
	df    map[string]int
	avgDL float64
	tf    []map[string]int
	dl    []int
}

func Build(docs []Doc) *Index {
	ix := &Index{docs: docs, df: map[string]int{}}
	total := 0
	for _, d := range docs {
		terms := tokenize(d.Text + " " + strings.Join(d.Tags, " ") + " " + d.ID)
		alias := tokenize(strings.Join(d.Aliases, " "))
		terms = append(terms, alias...)
		terms = append(terms, alias...) // 别名权重 2：它比描述更接近用户原话
		m := map[string]int{}
		for _, t := range terms {
			m[t]++
		}
		ix.tf = append(ix.tf, m)
		ix.dl = append(ix.dl, len(terms))
		total += len(terms)
		for t := range m {
			ix.df[t]++
		}
	}
	if len(docs) > 0 {
		ix.avgDL = float64(total) / float64(len(docs))
	}
	return ix
}

func Tokenize(s string) []string { return tokenize(s) }

func (ix *Index) Docs() []Doc { return append([]Doc{}, ix.docs...) }

// TopK 返回候选工具：核心工具无条件在前，其余按 BM25 排序。
// query 为空时只给核心工具——"没说清楚要干什么"的时候，摆一堆工具只会诱导瞎用。
func (ix *Index) TopK(query string, k int) []Hit {
	if k <= 0 {
		k = 6
	}
	var always []Hit
	var rest []Hit
	q := tokenize(query)
	qm := map[string]bool{}
	for _, t := range q {
		qm[t] = true
	}

	for i, d := range ix.docs {
		if d.Always {
			always = append(always, Hit{Doc: d, Score: math.Inf(1)})
			continue
		}
		if len(q) == 0 {
			continue
		}
		s := ix.bm25(i, qm)
		// 命中标签额外加权：标签是人写的"这个工具属于什么场景"，比正文更可靠
		for _, tag := range d.Tags {
			if qm[strings.ToLower(tag)] {
				s += 1.5
			}
		}
		if s > 0 {
			rest = append(rest, Hit{Doc: d, Score: s})
		}
	}

	sort.SliceStable(rest, func(a, b int) bool {
		if rest[a].Score != rest[b].Score {
			return rest[a].Score > rest[b].Score
		}
		return rest[a].Doc.ID < rest[b].Doc.ID // 同分按 ID 定序，保证可复现
	})

	out := append([]Hit{}, always...)
	remain := k - len(out)
	if remain < 0 {
		remain = 0
	}
	if len(rest) > remain {
		rest = rest[:remain]
	}
	return append(out, rest...)
}

// bm25 是标准 BM25 打分（k1=1.2, b=0.75）：比"按出现次数排"稳，
// 因为它会对"每个工具都出现的词"自动降权，正好压住"文件/读取"这类高频噪声。
func (ix *Index) bm25(i int, qm map[string]bool) float64 {
	const k1, b = 1.2, 0.75
	n := float64(len(ix.docs))
	dl := float64(ix.dl[i])
	var s float64
	for t := range qm {
		f := float64(ix.tf[i][t])
		if f == 0 {
			continue
		}
		df := float64(ix.df[t])
		idf := math.Log(1 + (n-df+0.5)/(df+0.5))
		s += idf * (f * (k1 + 1)) / (f + k1*(1-b+b*dl/den(ix.avgDL)))
	}
	return s
}

func den(avg float64) float64 {
	if avg <= 0 {
		return 1
	}
	return avg
}

// CostSaved 报告"收敛后省掉多少 schema token"，用于把收益说成数字而不是感觉。
func (ix *Index) CostSaved(hits []Hit, all []Doc) (kept, saved int) {
	in := map[string]bool{}
	for _, h := range hits {
		in[h.Doc.ID] = true
		kept += h.Doc.Cost
	}
	for _, d := range all {
		if !in[d.ID] {
			saved += d.Cost
		}
	}
	return kept, saved
}

// tokenize：英文按词、数字连写；中文按单字 + 相邻双字。
// 这样"读取日志最后几行"能命中描述里写"日志"和"读取"的工具，
// 不需要引入分词词典，也不会因为生僻词整句失配。
func tokenize(s string) []string {
	s = strings.ToLower(s)
	var out []string
	var latin strings.Builder
	var cjk []rune

	flushLatin := func() {
		if latin.Len() > 0 {
			out = append(out, latin.String())
			latin.Reset()
		}
	}
	flushCJK := func() {
		if len(cjk) == 0 {
			return
		}
		for i, r := range cjk {
			out = append(out, string(r))
			if i+1 < len(cjk) {
				out = append(out, string(cjk[i:i+2]))
			}
		}
		cjk = cjk[:0]
	}

	for _, r := range s {
		switch {
		case unicode.Is(unicode.Han, r):
			flushLatin()
			cjk = append(cjk, r)
		case unicode.IsLetter(r) || unicode.IsDigit(r) || r == '_' || r == '-' || r == '.':
			flushCJK()
			latin.WriteRune(r)
		default:
			flushLatin()
			flushCJK()
		}
	}
	flushLatin()
	flushCJK()
	return out
}
