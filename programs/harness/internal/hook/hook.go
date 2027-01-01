// Package hook 实现生命周期钩子：确定性动作不进上下文。
// 与"写进提示词"的区别：配置活在上下文之外，触发是确定的，不靠模型想起。
package hook

import (
	"context"
	"fmt"
	"strings"
	"time"
)

type Point string

const (
	SessionStart Point = "session_start"
	PreTool      Point = "pre_tool"
	PostTool     Point = "post_tool"
	PreCompact   Point = "pre_compact"
	Stop         Point = "stop"
)

type Input struct {
	RunID  string
	StepID string
	Point  Point
	Tool   string
	Args   map[string]any
	Risk   string
	Target string
	Tokens int
	Reason string
}

// Output 的 Context 只对 post_tool / session_start 生效，且必须显式返回才进上下文；
// Reason 是阻断原因，会被写进 tool_denied，模型能看见"为什么被拦"。
type Output struct {
	Block   bool
	Reason  string
	Context string
	Meta    map[string]string
}

type Hook struct {
	Name  string
	Point Point
	// Match 是工具名前缀，"*" 表示所有工具；非工具类钩子忽略该字段
	Match string
	Fn    func(ctx context.Context, in Input) (Output, error)
}

// Ran 会被原样写进 hook_ran 事件，所以字段必须带 json tag：
// 轨迹是跨语言的事实源（Python 基准、TUI 渲染层都要读），不能依赖 Go 的字段名。
type Ran struct {
	Name    string `json:"name"`
	Blocked bool   `json:"blocked"`
	DurMS   int64  `json:"dur_ms"`
	Err     string `json:"err,omitempty"`
}

type Registry struct {
	hooks []Hook
}

func New() *Registry { return &Registry{} }

func (r *Registry) Add(h Hook) {
	if h.Match == "" {
		h.Match = "*"
	}
	r.hooks = append(r.hooks, h)
}

func (r *Registry) Len() int { return len(r.hooks) }

// Run 顺序执行命中的钩子：任一 Block 立即短路，Context 按顺序拼接。
// 返回的 Ran 列表用于落 trace，方便回放"哪个钩子改了什么"。
func (r *Registry) Run(ctx context.Context, in Input) (Output, []Ran) {
	var out Output
	var ran []Ran
	for _, h := range r.hooks {
		if h.Point != in.Point {
			continue
		}
		if in.Tool != "" && h.Match != "*" && !strings.HasPrefix(in.Tool, h.Match) {
			continue
		}
		start := time.Now()
		o, err := h.Fn(ctx, in)
		rec := Ran{Name: h.Name, Blocked: o.Block, DurMS: time.Since(start).Milliseconds()}
		if err != nil {
			rec.Err = err.Error()
			// 钩子自己报错按"阻断"处理：宁可停下，不要带着不确定状态继续
			o = Output{Block: true, Reason: fmt.Sprintf("钩子 %s 执行失败: %v", h.Name, err)}
		}
		ran = append(ran, rec)
		if o.Context != "" {
			if out.Context != "" {
				out.Context += "\n"
			}
			out.Context += o.Context
		}
		if o.Reason != "" && out.Reason == "" {
			out.Reason = o.Reason
		}
		if o.Meta != nil {
			if out.Meta == nil {
				out.Meta = map[string]string{}
			}
			for k, v := range o.Meta {
				out.Meta[k] = v
			}
		}
		if o.Block {
			out.Block = true
			if out.Reason == "" {
				out.Reason = "钩子 " + h.Name + " 阻断"
			}
			return out, ran
		}
	}
	return out, ran
}
