// Package subagent 定义子 agent 的契约与并行判据。
// 核心约束：子 agent 有自己的上下文窗口，只回 summary——不回原始观测。
package subagent

import (
	"fmt"
	"sort"
	"strings"
)

type Spec struct {
	Name string `json:"name"`
	// Tools 为允许的工具白名单；为空时只给 R0 只读工具
	Tools []string `json:"tools"`
	// Writes 声明本子任务会写哪些目标，用于判定能不能并行
	Writes        []string `json:"writes"`
	ReadOnly      bool     `json:"read_only"`
	MaxSteps      int      `json:"max_steps"`
	SummaryTokens int      `json:"summary_tokens"`
}

type Result struct {
	Name       string   `json:"name"`
	ChildRunID string   `json:"child_run_id"`
	Summary    string   `json:"summary"`
	Tokens     int      `json:"tokens"`
	Steps      int      `json:"steps"`
	State      string   `json:"state"`
	Artifacts  []string `json:"artifacts,omitempty"`
}

// EffectiveSummaryTokens 是"回传上限"：子 agent 只允许把这么多 token 的结论送回主会话。
func (s Spec) EffectiveSummaryTokens() int {
	if s.SummaryTokens <= 0 {
		return 120
	}
	return s.SummaryTokens
}

// ShouldParallelize 是"什么时候不要并行"的判据，必须由代码而不是提示词执行：
// 子任务相互耦合（共享写入目标）时并行只会各改一部分、结果对不上。
func ShouldParallelize(specs []Spec) (bool, string) {
	if len(specs) == 0 {
		return false, "没有子任务"
	}
	if len(specs) == 1 {
		return false, "只有 1 个子任务，无需并行"
	}
	if len(specs) > 8 {
		return false, fmt.Sprintf("子任务数 %d 超过并发上限 8，改为串行分批", len(specs))
	}
	writes := map[string][]string{}
	for _, s := range specs {
		if s.ReadOnly {
			continue
		}
		for _, w := range s.Writes {
			w = strings.TrimSpace(w)
			if w == "" {
				continue
			}
			writes[w] = append(writes[w], s.Name)
		}
	}
	var conflicts []string
	for w, owners := range writes {
		if len(owners) > 1 {
			conflicts = append(conflicts, fmt.Sprintf("%s(%s)", w, strings.Join(owners, " + ")))
		}
	}
	if len(conflicts) > 0 {
		sort.Strings(conflicts)
		return false, "存在共享写入目标，耦合任务不能并行：" + strings.Join(conflicts, "，")
	}
	return true, "各子任务相互独立，可并行"
}
