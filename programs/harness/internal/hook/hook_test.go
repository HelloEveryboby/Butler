package hook

import (
	"context"
	"errors"
	"testing"
)

// 钩子是"最后一道确定性拦截"：一旦某个钩子说停，后面的钩子不许再跑，
// 因为后面的钩子可能是"补写审计日志"之类，跑了就等于给了半截状态。
func TestBlockShortCircuitsLaterHooks(t *testing.T) {
	r := New()
	var order []string
	r.Add(Hook{Name: "first", Point: PreTool, Fn: func(context.Context, Input) (Output, error) {
		order = append(order, "first")
		return Output{Block: true, Reason: "别动"}, nil
	}})
	r.Add(Hook{Name: "second", Point: PreTool, Fn: func(context.Context, Input) (Output, error) {
		order = append(order, "second")
		return Output{}, nil
	}})

	out, ran := r.Run(context.Background(), Input{Point: PreTool, Tool: "shell"})
	if !out.Block || out.Reason != "别动" {
		t.Fatalf("应短路阻断并保留理由，实际 %+v", out)
	}
	if len(order) != 1 {
		t.Fatalf("阻断后不得继续执行后续钩子，实际顺序 %v", order)
	}
	if len(ran) != 1 || !ran[0].Blocked {
		t.Fatalf("hook_ran 记录应只含被执行的那一个，实际 %+v", ran)
	}
}

// 钩子自己出错时按"阻断"处理：宁可停下，也不要带着不确定的副作用继续。
func TestHookErrorBecomesBlock(t *testing.T) {
	r := New()
	r.Add(Hook{Name: "broken", Point: PreTool, Fn: func(context.Context, Input) (Output, error) {
		return Output{}, errors.New("脚本挂了")
	}})
	out, ran := r.Run(context.Background(), Input{Point: PreTool, Tool: "fs.write"})
	if !out.Block {
		t.Fatal("钩子报错必须阻断")
	}
	if out.Reason == "" || ran[0].Err == "" {
		t.Fatalf("错误必须能被追查：reason=%q err=%q", out.Reason, ran[0].Err)
	}
}

// 点位与工具前缀都要过滤：post_tool 的钩子不能在 pre_tool 时被误触发。
func TestPointAndToolMatching(t *testing.T) {
	r := New()
	hits := 0
	r.Add(Hook{Name: "only-post", Point: PostTool, Fn: func(context.Context, Input) (Output, error) {
		hits++
		return Output{}, nil
	}})
	r.Add(Hook{Name: "only-fs", Point: PreTool, Match: "fs.", Fn: func(context.Context, Input) (Output, error) {
		hits++
		return Output{}, nil
	}})

	r.Run(context.Background(), Input{Point: PreTool, Tool: "shell"}) // 都不命中
	if hits != 0 {
		t.Fatalf("不该命中却命中了 %d 次", hits)
	}
	r.Run(context.Background(), Input{Point: PreTool, Tool: "fs.read"}) // 命中 only-fs
	if hits != 1 {
		t.Fatalf("前缀匹配失效，命中 %d 次", hits)
	}
	r.Run(context.Background(), Input{Point: PostTool, Tool: "shell"}) // 命中 only-post
	if hits != 2 {
		t.Fatalf("点位匹配失效，命中 %d 次", hits)
	}
}

// Context 按顺序拼接：多个钩子的附注都要进上下文，不能被后一个覆盖。
func TestContextConcatenated(t *testing.T) {
	r := New()
	r.Add(Hook{Name: "a", Point: PostTool, Fn: func(context.Context, Input) (Output, error) {
		return Output{Context: "A"}, nil
	}})
	r.Add(Hook{Name: "b", Point: PostTool, Fn: func(context.Context, Input) (Output, error) {
		return Output{Context: "B"}, nil
	}})
	out, _ := r.Run(context.Background(), Input{Point: PostTool, Tool: "fs.read"})
	if out.Context != "A\nB" {
		t.Fatalf("附注应按注册顺序拼接，实际 %q", out.Context)
	}
}
