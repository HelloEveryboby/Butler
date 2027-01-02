// Package eval 是"改 harness 之前先有的安全网"：把一次 run 的行为压成骨架，
// 和 golden 文件逐行比对，任何"决策序列变了"都会被立刻指出来。
//
// 为什么不是重新跑一遍模型：真实模型不保证可复现，重跑得到的差异里 90% 是采样噪声。
// 这里比的是**行为骨架**——调用了什么工具、哪里被拦、什么时候退出、模式怎么切换——
// 这些必须由 harness 决定，不该随模型抖动。
package eval

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"butler.dev/harness/internal/event"
)

type Story struct {
	Lines []string
}

func (s Story) Text() string { return strings.Join(s.Lines, "\n") }

// StoryOf 从事件流里只挑"会影响用户看到什么"的节点。
// 刻意丢掉：ts、hash、token 数、step 编号——这些会自然漂移，进 golden 只会制造噪声。
func StoryOf(evs []event.Event) Story {
	var lines []string
	for _, e := range evs {
		p := payloadMap(e)
		switch e.Kind {
		case event.RunStarted:
			lines = append(lines, fmt.Sprintf("start model=%s plan_mode=%v", str(p["model"]), p["plan_mode"]))
		case event.RunResumed:
			lines = append(lines, fmt.Sprintf("resumed from_step=%v", p["from_step"]))
		case event.ModelRequest:
			// 只记"这一步有没有技能/计划在身上"，不记 token
			lines = append(lines, fmt.Sprintf("think skills=%s catalog=%v",
				strList(p["skills_loaded"]), p["skills_catalog"]))
		case event.ModelResponse:
			if tool := str(p["tool"]); tool != "" {
				lines = append(lines, "call "+tool)
			} else {
				lines = append(lines, "answer "+firstRunes(str(p["text"]), 40))
			}
		case event.ToolProposed:
			lines = append(lines, fmt.Sprintf("propose %s risk=%s", str(p["tool"]), str(p["risk"])))
		case event.ApprovalRequested:
			rev := "?"
			if c, ok := p["confirm"].(map[string]any); ok {
				rev = fmt.Sprint(c["reversible"])
			}
			lines = append(lines, "confirm "+str(p["tool"])+" reversible="+rev)
		case event.ApprovalResolved:
			lines = append(lines, fmt.Sprintf("confirm→%v timeout=%v", p["approved"], p["timeout"]))
		case event.ToolDenied:
			lines = append(lines, fmt.Sprintf("denied %s effect=%s", str(p["tool"]), str(p["effect"])))
		case event.ToolResult:
			lines = append(lines, fmt.Sprintf("result %s ok=%v truncated=%v", str(p["tool"]), p["ok"], p["truncated"]))
		case event.HookRan:
			lines = append(lines, fmt.Sprintf("hook %s blocked=%v", str(p["point"]), p["blocked"]))
		case event.PlanWritten:
			lines = append(lines, "plan written")
		case event.PlanModeEntered:
			lines = append(lines, "plan mode enter")
		case event.PlanModeExited:
			lines = append(lines, "plan mode exit")
		case event.SkillLoaded:
			lines = append(lines, fmt.Sprintf("skill load %s dropped=%s", str(p["name"]), strList(p["dropped"])))
		case event.SubagentStarted:
			lines = append(lines, fmt.Sprintf("subagent start %s tools=%s", str(p["name"]), strList(p["tools"])))
		case event.SubagentFinished:
			lines = append(lines, fmt.Sprintf("subagent finish %s state=%s", str(p["name"]), str(p["state"])))
		case event.ContextCompacted:
			lines = append(lines, "compact "+strList(p["layers"]))
		case event.StepInterrupted:
			lines = append(lines, "interrupted")
		case event.RunFinished:
			lines = append(lines, "finish "+str(p["state"]))
		}
	}
	return Story{Lines: lines}
}

// Diff 逐行比对，报出第一处分歧：行号 + 期望 + 实际。
// 只报第一处是刻意的——第一个分歧之后的差异基本都是连带噪声。
func (s Story) Diff(want Story) error {
	n := len(s.Lines)
	if len(want.Lines) < n {
		n = len(want.Lines)
	}
	for i := 0; i < n; i++ {
		if s.Lines[i] != want.Lines[i] {
			return fmt.Errorf("第 %d 行行为发生变化:\n  期望: %s\n  实际: %s", i+1, want.Lines[i], s.Lines[i])
		}
	}
	if len(s.Lines) != len(want.Lines) {
		return fmt.Errorf("行数变化: 期望 %d 行，实际 %d 行（首个多余行：%s）",
			len(want.Lines), len(s.Lines), extra(s.Lines, want.Lines))
	}
	return nil
}

func extra(got, want []string) string {
	if len(got) > len(want) {
		return got[len(want)]
	}
	return "(缺失行)"
}

func LoadGolden(path string) (Story, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return Story{}, err
	}
	t := strings.TrimRight(string(raw), "\n")
	if t == "" {
		return Story{}, nil
	}
	return Story{Lines: strings.Split(t, "\n")}, nil
}

func WriteGolden(path string, s Story) error {
	return os.WriteFile(path, []byte(s.Text()+"\n"), 0o644)
}

// Compare 拿到的都是骨架：golden 缺失时直接报错，绝不"没有基准就算通过"。
func Compare(goldenPath string, got Story) error {
	want, err := LoadGolden(goldenPath)
	if err != nil {
		if os.IsNotExist(err) {
			return fmt.Errorf("缺少基准文件 %s：先 --write 生成，再人工确认它符合预期", goldenPath)
		}
		return err
	}
	if len(want.Lines) == 0 {
		return fmt.Errorf("基准文件 %s 是空的", goldenPath)
	}
	return got.Diff(want)
}

// ---- 小工具 ----

func payloadMap(e event.Event) map[string]any {
	if len(e.Payload) == 0 {
		return map[string]any{}
	}
	var m map[string]any
	if err := json.Unmarshal(e.Payload, &m); err != nil || m == nil {
		return map[string]any{}
	}
	return m
}

func str(v any) string {
	s, _ := v.(string)
	return s
}

func strList(v any) string {
	arr, ok := v.([]any)
	if !ok {
		if ss, ok := v.([]string); ok {
			return strings.Join(ss, ",")
		}
		return ""
	}
	out := make([]string, 0, len(arr))
	for _, it := range arr {
		if s, ok := it.(string); ok {
			out = append(out, s)
		}
	}
	return strings.Join(out, ",")
}

func firstRunes(s string, n int) string {
	r := []rune(strings.TrimSpace(s))
	if len(r) <= n {
		return string(r)
	}
	return string(r[:n]) + "…"
}
