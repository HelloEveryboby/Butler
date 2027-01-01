package acceptance

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"testing"

	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/loop"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/tool"
	"butler.dev/harness/internal/toolret"
)

// toolStub 造一个"存在但不干活"的工具，只用来撑工具数量。
func toolStub(name, desc string, risk policy.Risk) tool.Tool {
	return tool.Tool{
		Name: name, Description: desc, Risk: risk, Idempotent: true,
		InputSchema: "path:string", MaxOutputBytes: 1024,
		Run: func(context.Context, map[string]any) (map[string]any, []string, error) {
			return map[string]any{"ok": true}, nil, nil
		},
	}
}

func jsonUnmarshal(b []byte, v any) error { return json.Unmarshal(b, v) }

// fixtureTools 造 24 个工具，模拟 Butler 真实工具清单接进来之后的规模。
// 注意描述是"用户会怎么说"（intent 语言）而不是"实现是怎么写的"——
// 这条约束本身是检索能不能用的前提，别名列表同理。
func fixtureTools() []toolret.Doc {
	type row struct {
		id, text    string
		tags, alias []string
		always      bool
	}
	rows := []row{
		{"fs.read", "看某个文件里写了什么", []string{"fs", "读取"}, []string{"看文件", "打开文件", "内容"}, true},
		{"fs.write", "把内容写进文件", []string{"fs", "写入"}, []string{"写文件", "保存", "改文件"}, true},
		{"fs.list", "看看目录里都有啥", []string{"fs", "目录"}, []string{"列目录", "有哪些文件", "ls"}, false},
		{"log.tail", "看日志最后几行，排查报错", []string{"log", "日志"}, []string{"日志", "最后几行", "报错", "挂了", "崩了"}, false},
		{"log.grep", "在日志里搜某个词，可按时间过滤", []string{"log", "日志"}, []string{"日志里搜", "搜日志", "什么时候报错"}, false},
		{"notify.send", "给某个联系人发消息，要原话", []string{"通知", "消息"}, []string{"发消息", "告诉他", "转告", "微信"}, false},
		{"calendar.add", "安排一个会议或约会，要时间和标题", []string{"日历", "日程"}, []string{"开会", "加个会", "会", "约", "见面", "排一下", "定个时间"}, false},
		{"calendar.list", "看某天有什么安排", []string{"日历", "查询"}, []string{"安排", "日程", "我有空吗", "明天有会吗"}, false},
		{"music.play", "放首歌", []string{"音乐", "播放"}, []string{"放歌", "听歌", "来一首", "播放"}, false},
		{"music.search", "找歌、找专辑", []string{"音乐", "搜索"}, []string{"找歌", "这歌叫啥", "搜歌"}, false},
		{"photo.capture", "用摄像头拍一张", []string{"摄像", "拍照"}, []string{"拍照", "拍一张", "镜头"}, false},
		{"photo.ocr", "认图片上的字", []string{"图片", "识别"}, []string{"写了啥", "图上的字", "识别文字", "小票", "名片"}, false},
		{"net.fetch", "抓一个网页的正文", []string{"网络", "网页"}, []string{"网页", "链接", "抓一下", "打开网址"}, false},
		{"weather.query", "今天冷不冷、下不下雨", []string{"天气", "查询"}, []string{"天气", "冷不冷", "下雨", "空气质量", "穿什么"}, false},
		{"map.route", "从 A 到 B 怎么走、要多久", []string{"地图", "路线"}, []string{"怎么走", "走", "最快", "多久到", "导航", "路线"}, false},
		{"map.nearby", "附近有什么吃的、加油站在哪", []string{"地图", "附近"}, []string{"附近", "周边", "哪有", "好吃的"}, false},
		{"bill.summary", "这个月花了多少钱、花在哪", []string{"账单", "汇总"}, []string{"花了多少", "多少钱", "花钱", "支出", "消费", "账单"}, false},
		{"task.add", "记一件待办，到点提醒我", []string{"任务", "待办"}, []string{"提醒我", "记一下", "别忘了", "待办", "十分钟后"}, false},
		{"task.done", "把某件待办勾掉", []string{"任务", "完成"}, []string{"做完了", "勾掉", "完成"}, false},
		{"shell", "在沙箱里跑一条命令", []string{"shell", "命令"}, []string{"跑命令", "命令行", "终端"}, false},
		{"git.diff", "看工作区改了哪些地方", []string{"git", "代码"}, []string{"改了啥", "diff", "改动"}, false},
		{"git.commit", "把改动提交上去", []string{"git", "提交"}, []string{"提交", "commit"}, false},
		{"doc.search", "在文档库里找条目", []string{"文档", "搜索"}, []string{"文档里找", "制度", "资料", "查文档"}, false},
		{"device.status", "手环还有多少电、连没连上", []string{"设备", "状态"}, []string{"电量", "还有多少电", "连上了吗", "手环"}, false},
	}
	out := make([]toolret.Doc, 0, len(rows))
	for _, r := range rows {
		out = append(out, toolret.Doc{ID: r.id, Text: r.text, Tags: r.tags, Aliases: r.alias, Always: r.always, Cost: 40})
	}
	return out
}

// 闸门 24：候选收敛必须保住"该用的工具"，否则省下的 token 是拿错选换来的。
func TestToolRetrievalKeepsTheRightTool(t *testing.T) {
	docs := fixtureTools()
	ix := toolret.Build(docs)

	cases := []struct{ query, want string }{
		{"把日志最后 100 行发我看看", "log.tail"},
		{"日志里搜一下 timeout", "log.grep"},
		{"明天下午三点加个会和", "calendar.add"},
		{"我明天有什么安排", "calendar.list"},
		{"放首歌听听", "music.play"},
		{"这是张什么图，上面写了啥", "photo.ocr"},
		{"今天外面冷不冷", "weather.query"},
		{"从公司到机场怎么走最快", "map.route"},
		{"附近有什么好吃的", "map.nearby"},
		{"这个月花了多少钱", "bill.summary"},
		{"提醒我十分钟后喝水", "task.add"},
		{"看看工作区改了啥", "git.diff"},
		{"在文档里找一下报销制度", "doc.search"},
		{"手环还有多少电", "device.status"},
	}
	miss := 0
	for _, c := range cases {
		hits := ix.TopK(c.query, 5)
		var ids []string
		found := false
		for _, h := range hits {
			ids = append(ids, h.Doc.ID)
			if h.Doc.ID == c.want {
				found = true
			}
		}
		if !found {
			miss++
			t.Errorf("recall@5 漏了 %q：query=%q → %v", c.want, c.query, ids)
		}
		if len(hits) > 5 {
			t.Errorf("候选集超出 k：%d", len(hits))
		}
	}
	recall := float64(len(cases)-miss) / float64(len(cases))
	if recall < 0.95 {
		t.Fatalf("recall@5 = %.3f，低于 0.95 门槛", recall)
	}
}

// 闸门 25：核心工具必须永远在场——否则模型会遇到"手里没工具"的死局。
func TestToolRetrievalAlwaysIncludesCore(t *testing.T) {
	ix := toolret.Build(fixtureTools())
	for _, q := range []string{"", "随便说点什么", "asdfghjkl"} {
		hits := ix.TopK(q, 5)
		got := map[string]bool{}
		for _, h := range hits {
			got[h.Doc.ID] = true
		}
		if !got["fs.read"] || !got["fs.write"] {
			t.Fatalf("query=%q 时核心工具不在场: %v", q, got)
		}
	}
	// 空 query 只给核心工具：没说清要干什么的时候，摆一堆工具只会诱导瞎用
	if n := len(ix.TopK("", 8)); n != 2 {
		t.Fatalf("空 query 应只返回核心工具，实际 %d 个", n)
	}
}

// 闸门 26：收敛要真的省 token，并且结果是可复现的。
func TestToolRetrievalSavesBudgetDeterministically(t *testing.T) {
	docs := fixtureTools()
	ix := toolret.Build(docs)
	hits := ix.TopK("把日志最后 100 行发我看看", 5)
	kept, saved := ix.CostSaved(hits, docs)
	if saved <= 0 {
		t.Fatalf("应当省下 schema token，实际 kept=%d saved=%d", kept, saved)
	}
	all := 0
	for _, d := range docs {
		all += d.Cost
	}
	if kept >= all {
		t.Fatalf("收敛后不应比全量还大: kept=%d all=%d", kept, all)
	}

	first := idsOf(hits)
	for i := 0; i < 5; i++ {
		if got := idsOf(ix.TopK("把日志最后 100 行发我看看", 5)); strings.Join(got, ",") != strings.Join(first, ",") {
			t.Fatalf("第 %d 次顺序不同: %v vs %v", i, got, first)
		}
	}
}

func idsOf(hits []toolret.Hit) []string {
	out := make([]string, 0, len(hits))
	for _, h := range hits {
		out = append(out, h.Doc.ID)
	}
	return out
}

// 闸门 27：接进 loop 后，每步 schema 只带候选集，且轨迹里能看见"这步给了哪些工具"。
func TestLoopNarrowsSchemasPerTurn(t *testing.T) {
	r := newRig(t, nil)
	// 造一批真实可执行但各不相关的工具，撑出"工具很多"的场面
	for i := 0; i < 18; i++ {
		name := fmt.Sprintf("noop.tool%02d", i)
		r.reg.Register(toolStub(name, fmt.Sprintf("辅助工具 %02d 用于某些杂活", i), policy.R0))
	}
	r.reg.Register(toolStub("log.tail", "读取日志文件最后若干行", policy.R0))

	docs := make([]toolret.Doc, 0, 24)
	for _, n := range r.reg.Names() {
		desc := ""
		if tl, ok := r.reg.Get(n); ok {
			desc = tl.Description
		}
		cost := 20
		docs = append(docs, toolret.Doc{ID: n, Text: desc, Cost: cost, Always: n == "fs.read"})
	}
	ix := toolret.Build(docs)

	model := &fnModel{name: "fake", fn: func(req loop.Request) loop.Action {
		if req.Turn == 0 {
			return loop.Action{Tool: &loop.ToolCall{Name: "log.tail", Args: map[string]any{"path": "app.log"}}}
		}
		return loop.Action{Text: "看完了"}
	}}
	out, err := r.loop(loop.Config{ToolIndex: ix, ToolK: 5}).
		Run(context.Background(), "run-narrow", "tui:main", "把日志最后几行发我", model, nil)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	if out.State != loop.StateDone {
		t.Fatalf("收敛后仍应能选对工具并完成，实际 %s（%s）", out.State, out.Reason)
	}

	evs, _ := r.store.Load("run-narrow")
	narrowed := 0
	for _, e := range evs {
		if e.Kind != event.ModelRequest {
			continue
		}
		var p struct {
			Schemas []string `json:"schemas"`
			All     int      `json:"schemas_all"`
		}
		if err := jsonUnmarshal(e.Payload, &p); err != nil {
			t.Fatal(err)
		}
		if len(p.Schemas) > 6 {
			t.Fatalf("每步 schema 应收敛到 ≤6，实际 %d", len(p.Schemas))
		}
		if p.All <= len(p.Schemas) {
			t.Fatalf("应记录全量工具数以便对比，all=%d narrowed=%d", p.All, len(p.Schemas))
		}
		narrowed++
	}
	if narrowed == 0 {
		t.Fatal("没有 model_request 事件")
	}
}
