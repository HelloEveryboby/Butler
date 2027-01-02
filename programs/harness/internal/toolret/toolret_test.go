package toolret

import (
	"strings"
	"testing"
)

func TestTokenizeHandlesChineseWithoutSpaces(t *testing.T) {
	got := Tokenize("看日志最后几行 log.tail")
	has := func(s string) bool {
		for _, g := range got {
			if g == s {
				return true
			}
		}
		return false
	}
	for _, want := range []string{"看", "日志", "最后", "log.tail"} {
		if !has(want) {
			t.Fatalf("缺少词项 %q，实际 %v", want, got)
		}
	}
	if has("日志最后") {
		t.Fatal("不应生成四字以上的词项")
	}
}

// 这条测试锁死一个结论：检索能不能用，取决于工具描述有没有写成用户的话。
// 同样的算法、同样的 query，描述写成"实现语言"就会漏——所以"描述按意图写"是契约要求，不是风格偏好。
func TestDescriptionLanguageDecidesRecall(t *testing.T) {
	impl := []Doc{
		{ID: "calendar.add", Text: "CreateEvent(title,start,end) 调用 CalendarAPI 写入", Tags: []string{"calendar"}},
		{ID: "music.play", Text: "Player.Play(uri) 通过音频后端播放", Tags: []string{"audio"}},
	}
	intent := []Doc{
		{ID: "calendar.add", Text: "安排一个会议或约会，要时间和标题", Tags: []string{"日历"}, Aliases: []string{"开会", "加个会", "定个时间"}},
		{ID: "music.play", Text: "放首歌", Tags: []string{"音乐"}, Aliases: []string{"放歌", "听歌", "来一首"}},
	}
	q := "明天下午三点加个会"

	if hit(intent, q, "calendar.add") == false {
		t.Fatal("意图语言描述应当命中")
	}
	if hit(impl, q, "calendar.add") != false {
		t.Fatal("实现语言描述本应匹配不上——若命中说明测试数据已被改坏")
	}
}

func hit(docs []Doc, q, id string) bool {
	for _, h := range Build(docs).TopK(q, 5) {
		if h.Doc.ID == id {
			return true
		}
	}
	return false
}

func TestTopKRespectsKAndCore(t *testing.T) {
	docs := []Doc{
		{ID: "core.a", Text: "核心", Always: true},
		{ID: "core.b", Text: "核心", Always: true},
		{ID: "x", Text: "日志", Aliases: []string{"日志"}},
		{ID: "y", Text: "日志", Aliases: []string{"日志"}},
		{ID: "z", Text: "日志", Aliases: []string{"日志"}},
	}
	if n := len(Build(docs).TopK("看日志", 3)); n != 3 {
		t.Fatalf("k=3 应返回 3 条，实际 %d", n)
	}
	// 核心工具已占满 k，也不能被裁掉（宁可少给候选，也不能让模型手里没工具）
	if n := len(Build(docs).TopK("看日志", 1)); n != 2 {
		t.Fatalf("核心工具应保留，实际 %d 条: %v", n, ids(Build(docs).TopK("看日志", 1)))
	}
}

func ids(hits []Hit) string {
	var b []string
	for _, h := range hits {
		b = append(b, h.Doc.ID)
	}
	return strings.Join(b, ",")
}
