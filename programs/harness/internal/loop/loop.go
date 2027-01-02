// Package loop 是唯一的 Agent Loop：所有入口（TUI / 手机 / 语音 / 穿戴）都走这里，
// 只产出事件，不做任何渲染。
//
// P1 起，loop 还负责四件"harness 该管、模型不该管"的事：
//  1. 生命周期钩子（确定性动作不进上下文）
//  2. 子 agent 隔离与 summary-only 回传
//  3. 技能渐进披露（frontmatter 常驻、正文按需、共享预算）
//  4. 计划模式（只研究不改 → 批准后执行）
package loop

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"

	"butler.dev/harness/internal/budget"
	"butler.dev/harness/internal/compact"
	"butler.dev/harness/internal/event"
	"butler.dev/harness/internal/hook"
	"butler.dev/harness/internal/plan"
	"butler.dev/harness/internal/policy"
	"butler.dev/harness/internal/session"
	"butler.dev/harness/internal/skill"
	"butler.dev/harness/internal/subagent"
	"butler.dev/harness/internal/tool"
	"butler.dev/harness/internal/toolret"
)

type State string

const (
	StatePlanning         State = "planning"
	StateExecuting        State = "executing"
	StateAwaitingApproval State = "awaiting_approval"
	StateVerifying        State = "verifying"
	StateDone             State = "done"
	StateFailed           State = "failed"
	StateInterrupted      State = "interrupted"
)

type ToolCall struct {
	ID   string
	Name string
	Args map[string]any
}

type Action struct {
	Text string
	Tool *ToolCall
	Done bool
}

type Request struct {
	RunID     string
	StepID    string
	Turn      int
	Messages  []compact.Msg
	Plan      string
	Memory    string
	Schemas   []string
	Skills    []string // 常驻的"技能目录"：只有名字与何时用
	State     State
	PlanMode  bool
	ParentRun string
}

type Model interface {
	Name() string
	Next(ctx context.Context, req Request) (Action, error)
}

// Approver 是人在回路。没有 approver 就按"超时默认拒绝"处理，绝不默认放行。
type Approver interface {
	Ask(ctx context.Context, c policy.Confirm) (bool, error)
}

type Config struct {
	Budget  budget.Budget
	Compact compact.Options
	// ToolIndex + ToolK 开启"候选收敛"：每步只把 top-k 相关工具的 schema 送进上下文。
	// 不开启时行为不变（全量 schema），接 Butler 真实工具清单时再打开。
	ToolIndex *toolret.Index
	ToolK     int
	// Memory 每步重新取：压缩后、用户手改后都能复活最新内容
	Memory    func() string
	Hooks     *hook.Registry
	Skills    *skill.Session
	PlanMode  bool
	ParentRun string
}

type Loop struct {
	cfg      Config
	store    *session.Store
	bus      *event.Bus
	gate     *policy.Gate
	reg      *tool.Registry
	plans    *plan.Store
	pipeline *compact.Pipeline

	hooks     *hook.Registry
	skills    *skill.Session
	planMode  bool
	toolIndex *toolret.Index
	toolK     int

	// 子 agent：childModel 由外部注入；depth>=1 的 loop 不允许再派子 agent
	childModel Model
	depth      int

	runID      string
	sessionKey string
}

func New(cfg Config, st *session.Store, bus *event.Bus, gate *policy.Gate, reg *tool.Registry, plans *plan.Store) *Loop {
	if cfg.Budget.Steps == 0 {
		cfg.Budget = budget.Default()
	}
	if cfg.Compact == (compact.Options{}) {
		cfg.Compact = compact.DefaultOptions()
	}
	return &Loop{
		cfg: cfg, store: st, bus: bus, gate: gate, reg: reg, plans: plans,
		pipeline:  compact.NewPipeline(cfg.Compact),
		toolIndex: cfg.ToolIndex, toolK: cfg.ToolK,
		hooks: cfg.Hooks, skills: cfg.Skills, planMode: cfg.PlanMode,
	}
}

// SetChildModel 注入子 agent 使用的模型；不注入则 task.run 会被拒绝。
func (l *Loop) SetChildModel(m Model) { l.childModel = m }

type Outcome struct {
	RunID             string       `json:"run_id"`
	State             State        `json:"state"`
	Reason            string       `json:"reason,omitempty"`
	Steps             int          `json:"steps"`
	Usage             budget.Usage `json:"usage"`
	Answer            string       `json:"answer,omitempty"`
	CompactionLayers  []string     `json:"compaction_layers,omitempty"`
	LastPrefixHit     float64      `json:"last_prefix_hit"`
	MinPrefixHit      float64      `json:"min_prefix_hit"`
	UndeclaredChanges []string     `json:"undeclared_changes,omitempty"`
	Subagents         int          `json:"subagents"`
	HooksRan          int          `json:"hooks_ran"`
	PlanMode          bool         `json:"plan_mode"`
}

func (l *Loop) emit(runID, sessionKey, stepID string, k event.Kind, payload any) (event.Event, error) {
	e, err := l.store.Append(runID, sessionKey, event.Event{
		StepID:  stepID,
		Kind:    k,
		Payload: event.MustPayload(payload),
	})
	if err != nil {
		return e, err
	}
	l.bus.Publish(e)
	return e, nil
}

func (l *Loop) runHooks(ctx context.Context, in hook.Input, runID, sessionKey, stepID string, out *Outcome) hook.Output {
	if l.hooks == nil || l.hooks.Len() == 0 {
		return hook.Output{}
	}
	o, ran := l.hooks.Run(ctx, in)
	if len(ran) > 0 {
		out.HooksRan += len(ran)
		_, _ = l.emit(runID, sessionKey, stepID, event.HookRan, map[string]any{
			"point": in.Point, "tool": in.Tool, "blocked": o.Block, "ran": ran,
		})
	}
	return o
}

// Run 起一次新 run。runID 由调用方给，便于外部（gateway / CLI）先建索引。
func (l *Loop) Run(ctx context.Context, runID, sessionKey, prompt string, model Model, ap Approver) (*Outcome, error) {
	// 新 run 不继承任何历史会话授权
	l.gate.ClearSession()
	l.runID, l.sessionKey = runID, sessionKey

	payload := map[string]any{
		"session_key": sessionKey,
		"prompt":      prompt,
		"model":       model.Name(),
		"budget":      l.cfg.Budget,
		"plan_mode":   l.planMode,
	}
	if l.cfg.ParentRun != "" {
		payload["parent_run"] = l.cfg.ParentRun
	}
	if _, err := l.emit(runID, sessionKey, "", event.RunStarted, payload); err != nil {
		return nil, err
	}

	out := &Outcome{RunID: runID, State: StateExecuting, MinPrefixHit: 1, PlanMode: l.planMode}
	if l.planMode {
		out.State = StatePlanning
		if _, err := l.emit(runID, sessionKey, "", event.PlanModeEntered, map[string]any{
			"reason": "以计划模式启动：先研究、写方案，批准后才执行",
		}); err != nil {
			return nil, err
		}
	}
	msgs := []compact.Msg{{
		ID: "u-0", Role: compact.RoleUser, Kind: compact.KindText, Content: prompt, Turn: 0,
	}}

	// 会话启动钩子：只有显式返回 Context 才进上下文
	if o := l.runHooks(ctx, hook.Input{RunID: runID, Point: hook.SessionStart}, runID, sessionKey, "", out); o.Context != "" {
		msgs = append(msgs, compact.Msg{
			ID: "hook-session", Role: compact.RoleSystem, Kind: compact.KindText,
			Content: o.Context, Pinned: true, Turn: 0,
		})
	}

	usage := l.cfg.Budget.NewUsage()
	return l.drive(ctx, out, usage, 0, runID, sessionKey, msgs, model, ap)
}

func (l *Loop) drive(ctx context.Context, out *Outcome, usage *budget.Usage, turn int,
	runID, sessionKey string, msgs []compact.Msg, model Model, ap Approver) (*Outcome, error) {

	fails := 0
	for {
		if err := ctx.Err(); err != nil {
			return l.finish(ctx, out, runID, sessionKey, StateInterrupted, "用户中断", usage, msgs)
		}
		if err := usage.Exceeded(l.cfg.Budget); err != nil {
			return l.finish(ctx, out, runID, sessionKey, StateFailed, err.Error(), usage, msgs)
		}

		stepNo := usage.Steps + 1
		stepID := fmt.Sprintf("s%04d", stepNo)
		usage.AddStep()
		if _, err := l.emit(runID, sessionKey, stepID, event.StepStarted, map[string]any{
			"step": stepNo, "turn": turn, "plan_mode": l.planMode,
		}); err != nil {
			return nil, err
		}

		out.PlanMode = l.planMode
		if l.planMode {
			out.State = StatePlanning
		} else if out.State == StatePlanning {
			out.State = StateExecuting
		}

		// 每步前重读计划文件：压缩会吃掉对话里的计划，文件不会
		planText, _ := l.plans.Read(runID)
		var memText string
		if l.cfg.Memory != nil {
			memText = l.cfg.Memory()
		}
		msgs = l.syncSkills(msgs)

		// 压缩前钩子：给"备份轨迹 / 落盘关键状态"留确定性切入点
		if l.hooks != nil && l.cfg.Compact.CollapseAtTokens > 0 &&
			compact.Total(msgs) > l.cfg.Compact.CollapseAtTokens {
			l.runHooks(ctx, hook.Input{
				RunID: runID, StepID: stepID, Point: hook.PreCompact,
				Tokens: compact.Total(msgs),
			}, runID, sessionKey, stepID, out)
		}

		res := l.pipeline.Apply(msgs, turn, planText, memText, todoOf(msgs))
		if len(res.Layers) > 0 {
			if _, err := l.emit(runID, sessionKey, stepID, event.ContextCompacted, map[string]any{
				"layers":           res.Layers,
				"tokens_before":    res.TokensBefore,
				"tokens_after":     res.TokensAfter,
				"reinjected":       res.Reinjected,
				"prefix_hit_ratio": res.PrefixHitRatio,
				"turn":             turn,
			}); err != nil {
				return nil, err
			}
			out.CompactionLayers = mergeLayers(out.CompactionLayers, res.Layers)
			if res.PrefixHitRatio > 0 {
				out.LastPrefixHit = res.PrefixHitRatio
				if res.PrefixHitRatio < out.MinPrefixHit {
					out.MinPrefixHit = res.PrefixHitRatio
				}
			}
		}
		msgs = res.Messages

		ctxTokens := compact.Total(msgs)
		usage.AddTokens(ctxTokens)
		var skillNames []string
		if l.skills != nil {
			skillNames = l.skills.LoadedNames()
		}
		catalog := l.skillCatalog()
		schemaNames, allSchemas := l.schemaNamesFor(msgs)
		if _, err := l.emit(runID, sessionKey, stepID, event.ModelRequest, map[string]any{
			"step": stepNo, "tokens": ctxTokens, "messages": len(msgs), "turn": turn,
			"skills_loaded": skillNames, "skills_catalog": len(catalog),
			"schemas": schemaNames, "schemas_all": allSchemas,
		}); err != nil {
			return nil, err
		}

		schemas, allSchemas := l.schemasFor(msgs)
		action, err := model.Next(ctx, Request{
			RunID: runID, StepID: stepID, Turn: turn, Messages: msgs,
			Plan: planText, Memory: memText, Schemas: schemas,
			Skills: l.skillCatalog(), State: out.State, PlanMode: l.planMode,
		})
		if err != nil {
			return l.finish(ctx, out, runID, sessionKey, StateFailed, "model: "+err.Error(), usage, msgs)
		}

		if _, err := l.emit(runID, sessionKey, stepID, event.ModelResponse, map[string]any{
			"text": action.Text, "tool": toolName(action.Tool), "args": argsOf(action.Tool),
			"final": action.Tool == nil,
		}); err != nil {
			return nil, err
		}
		usage.AddTokens(compact.EstTokens(action.Text))

		if strings.TrimSpace(action.Text) != "" {
			out.Answer = action.Text
			msgs = append(msgs, compact.Msg{
				ID: fmt.Sprintf("a-%d", stepNo), Role: compact.RoleAssistant,
				Kind: compact.KindDecision, Content: action.Text, Turn: turn,
			})
		}
		if action.Tool == nil {
			return l.finish(ctx, out, runID, sessionKey, StateDone, "", usage, msgs)
		}

		// ---- 控制类工具：计划模式 / 技能加载 / 子 agent ----
		if obs, handled, herr := l.handleControlTool(ctx, action.Tool, runID, sessionKey, stepID, ap, out); herr != nil {
			return l.finish(ctx, out, runID, sessionKey, StateFailed, herr.Error(), usage, msgs)
		} else if handled {
			msgs = append(msgs, compact.Msg{
				ID: fmt.Sprintf("o-%d", stepNo), Role: compact.RoleObservation,
				Kind: compact.KindObservation, Content: obs, Turn: turn,
			})
			turn++
			continue
		}

		t, ok := l.reg.Get(action.Tool.Name)
		if !ok {
			if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
				"tool": action.Tool.Name, "reason": "未知工具", "effect": "unknown_tool",
			}); err != nil {
				return nil, err
			}
			msgs = noteDenial(msgs, stepNo, turn, action.Tool.Name, "unknown_tool", "该工具不存在或未授权")
			fails++
			turn++
			if fails >= 3 {
				return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
			}
			continue
		}

		// 计划模式只读：写类与执行类工具拦在权限门之前
		if l.planMode && !readOnlyInPlanMode(t) {
			if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
				"tool": t.Name, "effect": "plan_mode_blocked",
				"reason": "plan 模式只读：先 plan.write 写方案，plan.approve 审批后才能执行",
			}); err != nil {
				return nil, err
			}
			msgs = noteDenial(msgs, stepNo, turn, t.Name, "plan_mode_blocked",
				"当前是计划模式，只允许只读操作；先 plan.write 写方案，plan.approve 批准后才能执行")
			fails++
			turn++
			if fails >= 3 {
				return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
			}
			continue
		}

		call := policy.Call{
			Tool:      t.Name,
			Risk:      t.Risk,
			Target:    targetOf(action.Tool.Args),
			Utterance: strArg(action.Tool.Args, "utterance"),
			Writes:    writesOf(t.Name, action.Tool.Args),
		}
		if _, err := l.emit(runID, sessionKey, stepID, event.ToolProposed, map[string]any{
			"tool": t.Name, "args": action.Tool.Args, "risk": t.Risk.String(), "target": call.Target,
		}); err != nil {
			return nil, err
		}

		dec := l.gate.Check(call)
		if dec.Effect == policy.Ask {
			out.State = StateAwaitingApproval
			if _, err := l.emit(runID, sessionKey, stepID, event.ApprovalRequested, map[string]any{
				"tool": t.Name, "confirm": dec.Confirm, "risk": t.Risk.String(),
			}); err != nil {
				return nil, err
			}
			approved, aerr := askApprover(ctx, ap, dec.Confirm)
			timeout := aerr != nil || ap == nil
			if _, err := l.emit(runID, sessionKey, stepID, event.ApprovalResolved, map[string]any{
				"approved": approved, "timeout": timeout, "reason": dec.Reason,
			}); err != nil {
				return nil, err
			}
			if approved {
				l.gate.GrantSession(call)
				out.State = StateExecuting
			} else {
				reason := "用户拒绝"
				if timeout {
					reason = "确认超时，默认拒绝"
				}
				if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
					"tool": t.Name, "reason": reason, "effect": "denied_by_timeout",
				}); err != nil {
					return nil, err
				}
				fails++
				turn++
				if fails >= 3 {
					return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
				}
				continue
			}
		} else if dec.Effect == policy.Deny {
			if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
				"tool": t.Name, "reason": dec.Reason, "effect": "deny",
			}); err != nil {
				return nil, err
			}
			msgs = noteDenial(msgs, stepNo, turn, t.Name, "deny", dec.Reason)
			fails++
			turn++
			if fails >= 3 {
				return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
			}
			continue
		}

		// PreToolUse 钩子：规则之外的第二道确定性拦截（例如直接禁掉 rm -rf）
		if o := l.runHooks(ctx, hook.Input{
			RunID: runID, StepID: stepID, Point: hook.PreTool,
			Tool: t.Name, Args: action.Tool.Args, Risk: t.Risk.String(), Target: call.Target,
		}, runID, sessionKey, stepID, out); o.Block {
			if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
				"tool": t.Name, "reason": o.Reason, "effect": "hook_blocked",
			}); err != nil {
				return nil, err
			}
			msgs = noteDenial(msgs, stepNo, turn, t.Name, "hook_blocked", o.Reason)
			fails++
			turn++
			if fails >= 3 {
				return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
			}
			continue
		}

		tr := l.reg.Exec(ctx, runID, t, action.Tool.Args)

		// 工具自己拒绝执行（沙箱筛掉危险命令、沙箱不可用）≠ 执行失败：
		// 必须记成 tool_denied，否则回放时会被读成"跑了但报错"，安全审计得出反的结论。
		if tr.Denied != nil {
			if _, err := l.emit(runID, sessionKey, stepID, event.ToolDenied, map[string]any{
				"tool": t.Name, "rule": tr.Denied.Rule, "reason": tr.Denied.Reason,
				"effect": tr.Denied.EffectName(),
			}); err != nil {
				return nil, err
			}
			reason := tr.Denied.Reason
			if tr.Denied.Rule != "" {
				reason = "[" + tr.Denied.Rule + "] " + reason
			}
			msgs = noteDenial(msgs, stepNo, turn, t.Name, tr.Denied.EffectName(), reason)
			fails++
			turn++
			if fails >= 3 {
				return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
			}
			continue
		}

		usage.AddUplink(tr.Bytes)
		sum := observationSummary(t.Name, tr)

		// PostToolUse 钩子：默认不进上下文，只有显式返回 Context 才注入。
		// 必须在落 tool_result 之前跑，否则轨迹里记的不是模型真正看到的东西。
		if o := l.runHooks(ctx, hook.Input{
			RunID: runID, StepID: stepID, Point: hook.PostTool,
			Tool: t.Name, Args: action.Tool.Args, Risk: t.Risk.String(), Target: call.Target,
		}, runID, sessionKey, stepID, out); o.Context != "" {
			sum += "\n[hook] " + o.Context
		}

		if _, err := l.emit(runID, sessionKey, stepID, event.ToolResult, map[string]any{
			"tool": t.Name, "ok": tr.OK, "bytes": tr.Bytes, "truncated": tr.Truncated,
			"artifact_id": tr.ArtifactID, "writes": tr.Writes, "summary": sum, "err": tr.Err,
		}); err != nil {
			return nil, err
		}

		if !tr.OK {
			fails++
		} else {
			fails = 0
		}
		msgs = append(msgs, compact.Msg{
			ID: fmt.Sprintf("o-%d", stepNo), Role: compact.RoleObservation,
			Kind: compact.KindObservation, Content: sum, Turn: turn, ArtifactID: tr.ArtifactID,
		})
		turn++
		if fails >= 3 {
			return l.finish(ctx, out, runID, sessionKey, StateFailed, "连续 3 次工具失败", usage, msgs)
		}
	}
}

// noteDenial 把拒绝理由写进观测。模型必须知道自己为什么被拦，
// 否则它会原地重试同一条命令——实测就是这样撞上"连续 3 次工具失败"的。
func noteDenial(msgs []compact.Msg, stepNo, turn int, toolName, effect, reason string) []compact.Msg {
	return append(msgs, compact.Msg{
		ID: fmt.Sprintf("d-%d", stepNo), Role: compact.RoleObservation, Kind: compact.KindObservation,
		Content: fmt.Sprintf("工具 %s 被拒绝（%s）：%s。这一步没有执行，请换个做法。", toolName, effect, reason),
		Turn:    turn,
	})
}

// handleControlTool 处理计划模式、技能加载、子 agent 派发这类"harness 自己的工具"：
// 它们需要访问 run 级状态（计划模式开关、审批人、子 agent 模型），不适合放通用注册表。
func (l *Loop) handleControlTool(ctx context.Context, c *ToolCall, runID, sessionKey, stepID string,
	ap Approver, out *Outcome) (string, bool, error) {

	switch c.Name {
	case "plan.write":
		content := strArg(c.Args, "content")
		if strings.TrimSpace(content) == "" {
			return "plan.write 缺少 content", true, nil
		}
		if err := l.plans.Write(runID, content); err != nil {
			return "写计划失败: " + err.Error(), true, nil
		}
		if _, err := l.emit(runID, sessionKey, stepID, event.PlanWritten, map[string]any{
			"bytes": len(content), "plan_mode": l.planMode,
		}); err != nil {
			return "", true, err
		}
		return fmt.Sprintf("计划已写入 plans/%s.md（%d 字节，%d 行）",
			runID, len(content), strings.Count(content, "\n")+1), true, nil

	case "plan.approve":
		planText, _ := l.plans.Read(runID)
		if strings.TrimSpace(planText) == "" {
			return "还没有计划可审批：先调用 plan.write", true, nil
		}
		confirm := policy.Confirm{
			Target:      "plan:" + runID,
			Utterance:   clipText(planText, 160),
			Reversible:  false,
			TimeoutDeny: true,
			Reason:      "退出计划模式后模型将获得写与执行权限",
		}
		if _, err := l.emit(runID, sessionKey, stepID, event.ApprovalRequested, map[string]any{
			"tool": "plan.approve", "confirm": confirm, "risk": "R2",
		}); err != nil {
			return "", true, err
		}
		approved, aerr := askApprover(ctx, ap, &confirm)
		timeout := aerr != nil || ap == nil
		if _, err := l.emit(runID, sessionKey, stepID, event.ApprovalResolved, map[string]any{
			"approved": approved, "timeout": timeout, "tool": "plan.approve",
		}); err != nil {
			return "", true, err
		}
		if !approved {
			return "审批未通过，仍在计划模式（不修改任何文件）", true, nil
		}
		l.planMode = false
		out.PlanMode = false
		if _, err := l.emit(runID, sessionKey, stepID, event.PlanModeExited, map[string]any{
			"approved": true,
		}); err != nil {
			return "", true, err
		}
		return "已退出计划模式，可以执行计划", true, nil

	case "skill.load":
		name := strArg(c.Args, "name")
		if l.skills == nil {
			return "本 run 没有启用技能目录", true, nil
		}
		sk, _, err := l.skills.Load(name)
		if err != nil {
			return err.Error(), true, nil
		}
		if _, err := l.emit(runID, sessionKey, stepID, event.SkillLoaded, map[string]any{
			"name": sk.Name, "used_tokens": l.skills.UsedTokens(),
			"loaded": l.skills.LoadedNames(), "dropped": l.skills.Dropped(),
		}); err != nil {
			return "", true, err
		}
		return fmt.Sprintf("已加载技能 %s（正文 %d token，当前已加载 %v）",
			sk.Name, compact.EstTokens(sk.Body), l.skills.LoadedNames()), true, nil

	case "task.run":
		spec := subagent.Spec{
			Name:          strArg(c.Args, "name"),
			Tools:         strSlice(c.Args["tools"]),
			Writes:        strSlice(c.Args["writes"]),
			ReadOnly:      boolArg(c.Args, "read_only"),
			MaxSteps:      intArg(c.Args, "max_steps"),
			SummaryTokens: intArg(c.Args, "summary_tokens"),
		}
		res, err := l.spawnChild(ctx, spec, strArg(c.Args, "prompt"), out)
		if err != nil {
			return "子任务失败: " + err.Error(), true, nil
		}
		return fmt.Sprintf("子任务 %s 完成（child_run=%s，%d 步，%d token）：%s",
			res.Name, res.ChildRunID, res.Steps, res.Tokens, res.Summary), true, nil

	case "task.batch":
		specs, prompts, err := parseBatch(c.Args)
		if err != nil {
			return "task.batch 参数错误: " + err.Error(), true, nil
		}
		parallel, why := subagent.ShouldParallelize(specs)
		if !parallel {
			var parts []string
			for i, s := range specs {
				res, serr := l.spawnChild(ctx, s, prompts[i], out)
				if serr != nil {
					parts = append(parts, fmt.Sprintf("%s 失败: %v", s.Name, serr))
					continue
				}
				parts = append(parts, fmt.Sprintf("%s: %s", res.Name, res.Summary))
			}
			return fmt.Sprintf("串行执行（%s）：%s", why, strings.Join(parts, " | ")), true, nil
		}
		results := make([]string, len(specs))
		done := make(chan struct{}, len(specs))
		for i, s := range specs {
			i, s := i, s
			go func() {
				defer func() { done <- struct{}{} }()
				if res, serr := l.spawnChild(ctx, s, prompts[i], out); serr == nil {
					results[i] = fmt.Sprintf("%s: %s", res.Name, res.Summary)
				} else {
					results[i] = fmt.Sprintf("%s 失败: %v", s.Name, serr)
				}
			}()
		}
		for range specs {
			<-done
		}
		return fmt.Sprintf("并行执行（%s）：%s", why, strings.Join(results, " | ")), true, nil
	}
	return "", false, nil
}

// spawnChild 起一个隔离的子 run：独立轨迹、独立上下文、独立工具白名单、独立预算。
// 关键约束：子 agent 拿不到 approver（不能替用户确认 R2/R3），也不能再派子 agent。
func (l *Loop) spawnChild(ctx context.Context, spec subagent.Spec, prompt string, out *Outcome) (subagent.Result, error) {
	if l.childModel == nil {
		return subagent.Result{}, fmt.Errorf("未配置子 agent 模型")
	}
	if l.depth >= 1 {
		return subagent.Result{}, fmt.Errorf("子 agent 不允许再派子 agent")
	}
	if strings.TrimSpace(prompt) == "" {
		return subagent.Result{}, fmt.Errorf("缺少 prompt")
	}

	childReg := l.newChildRegistry(spec)
	childRun := session.NewRunID()
	childKey := l.sessionKey + ":child"

	childCfg := Config{
		Budget: budget.Budget{
			Tokens:      maxInt(l.cfg.Budget.Tokens/2, 8000),
			Steps:       maxInt(spec.MaxSteps, 12),
			WallclockMS: 300000,
			UplinkBytes: l.cfg.Budget.UplinkBytes / 2,
		},
		Compact:   l.cfg.Compact,
		Memory:    l.cfg.Memory,
		Hooks:     l.cfg.Hooks,
		PlanMode:  l.planMode,
		ParentRun: l.runID,
	}
	if l.skills != nil {
		childCfg.Skills = skill.NewSession(l.skills.Catalog(), 800)
	}
	child := New(childCfg, l.store, l.bus,
		policy.NewGate(l.gate.PolicyRules(), l.gate.UserRules()), childReg, l.plans)
	child.depth = l.depth + 1

	if _, err := l.emit(l.runID, l.sessionKey, "", event.SubagentStarted, map[string]any{
		"name": spec.Name, "child_run": childRun, "tools": childReg.Names(),
		"read_only": spec.ReadOnly, "plan_mode": l.planMode,
	}); err != nil {
		return subagent.Result{}, err
	}
	out.Subagents++

	// 子 agent 没有 approver：R2/R3 一律按"超时默认拒绝"
	res, err := child.Run(ctx, childRun, childKey, prompt, l.childModel, nil)
	if err != nil {
		return subagent.Result{}, err
	}

	summary := clipToTokens(res.Answer, spec.EffectiveSummaryTokens())
	if _, err := l.emit(l.runID, l.sessionKey, "", event.SubagentFinished, map[string]any{
		"name": spec.Name, "child_run": childRun, "state": string(res.State),
		"steps": res.Steps, "tokens": res.Usage.Tokens,
		"summary_tokens": compact.EstTokens(summary),
	}); err != nil {
		return subagent.Result{}, err
	}

	return subagent.Result{
		Name: spec.Name, ChildRunID: childRun, Summary: summary,
		Tokens: res.Usage.Tokens, Steps: res.Steps, State: string(res.State),
	}, nil
}

func (l *Loop) newChildRegistry(spec subagent.Spec) *tool.Registry {
	reg := tool.NewRegistry(l.reg.Artifacts())
	if len(spec.Tools) > 0 {
		for _, n := range spec.Tools {
			if t, ok := l.reg.Get(n); ok {
				reg.Register(t)
			}
		}
		return reg
	}
	// 未显式授权时只给只读工具：子 agent 的默认权限必须比父 agent 更小
	for _, n := range l.reg.Names() {
		if t, ok := l.reg.Get(n); ok && t.Risk == policy.R0 {
			reg.Register(t)
		}
	}
	return reg
}

func (l *Loop) finish(ctx context.Context, out *Outcome, runID, sessionKey string, st State,
	reason string, usage *budget.Usage, msgs []compact.Msg) (*Outcome, error) {

	out.State = st
	out.Reason = reason
	out.Steps = usage.Steps
	out.Usage = *usage
	out.PlanMode = l.planMode

	l.runHooks(ctx, hook.Input{
		RunID: runID, Point: hook.Stop, Reason: reason, Tokens: usage.Tokens,
	}, runID, sessionKey, "", out)

	payload := map[string]any{
		"state": st, "reason": reason, "steps": usage.Steps,
		"tokens": usage.Tokens, "uplink_bytes": usage.UplinkBytes, "answer": out.Answer,
		"plan_mode": l.planMode,
	}
	if _, err := l.emit(runID, sessionKey, "", event.RunFinished, payload); err != nil {
		return nil, err
	}
	return out, nil
}

// Resume 从轨迹恢复：不重放已完成 step，飞行中的 step 标为 interrupted。
func (l *Loop) Resume(ctx context.Context, runID string, model Model, ap Approver) (*Outcome, error) {
	evs, err := l.store.Load(runID)
	if err != nil {
		return nil, err
	}
	// 会话临时授权不跨进程继承
	l.gate.ClearSession()
	l.runID = runID

	sessionKey := "default"
	prompt := ""
	steps := 0
	var msgs []compact.Msg
	var tokens int
	open := ""
	finishedState := State("")
	var finishedPayload map[string]any

	for _, e := range evs {
		switch e.Kind {
		case event.RunStarted:
			var p struct {
				SessionKey string `json:"session_key"`
				Prompt     string `json:"prompt"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if p.SessionKey != "" {
				sessionKey = p.SessionKey
			}
			prompt = p.Prompt
			msgs = []compact.Msg{{ID: "u-0", Role: compact.RoleUser, Kind: compact.KindText, Content: prompt, Turn: 0}}
		case event.StepStarted:
			steps++
			open = e.StepID
		case event.ModelRequest:
			var p struct {
				Tokens int `json:"tokens"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			tokens += p.Tokens
		case event.ModelResponse:
			var p struct {
				Text string `json:"text"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if strings.TrimSpace(p.Text) != "" {
				msgs = append(msgs, compact.Msg{
					ID: fmt.Sprintf("a-%d", steps), Role: compact.RoleAssistant,
					Kind: compact.KindDecision, Content: p.Text, Turn: steps - 1,
				})
			}
		case event.ToolResult:
			var p struct {
				Tool       string `json:"tool"`
				Summary    string `json:"summary"`
				ArtifactID string `json:"artifact_id"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			if open == e.StepID {
				open = ""
			}
			msgs = append(msgs, compact.Msg{
				ID: fmt.Sprintf("o-%d", steps), Role: compact.RoleObservation,
				Kind: compact.KindObservation, Content: p.Summary, Turn: steps - 1,
				ArtifactID: p.ArtifactID,
			})
		case event.ToolDenied, event.StepInterrupted:
			if open == e.StepID {
				open = ""
			}
		case event.RunFinished:
			var p struct {
				State  string `json:"state"`
				Reason string `json:"reason"`
				Answer string `json:"answer"`
			}
			_ = json.Unmarshal(e.Payload, &p)
			finishedState = State(p.State)
			finishedPayload = map[string]any{"reason": p.Reason, "answer": p.Answer}
		}
	}
	l.sessionKey = sessionKey

	out := &Outcome{RunID: runID, Steps: steps, MinPrefixHit: 1, PlanMode: l.planMode}
	out.Usage.Tokens = tokens
	out.Usage.Steps = steps

	if finishedState != "" {
		out.State = finishedState
		if finishedPayload != nil {
			out.Reason, _ = finishedPayload["reason"].(string)
			out.Answer, _ = finishedPayload["answer"].(string)
		}
		return out, nil
	}

	if open != "" {
		if _, err := l.emit(runID, sessionKey, open, event.StepInterrupted, map[string]any{
			"reason": "进程中断，该 step 未完成，不重放副作用",
		}); err != nil {
			return nil, err
		}
	}

	if _, err := l.emit(runID, sessionKey, "", event.RunResumed, map[string]any{
		"from_step": steps, "model": model.Name(), "recovered_messages": len(msgs),
	}); err != nil {
		return nil, err
	}

	usage := l.cfg.Budget.NewUsage()
	usage.Steps = steps
	usage.Tokens = tokens
	out.State = StateExecuting
	return l.drive(ctx, out, usage, steps, runID, sessionKey, msgs, model, ap)
}

// syncSkills 把"已加载技能正文"同步成 pinned 消息：被预算挤掉的下车，新加载的上车。
func (l *Loop) syncSkills(msgs []compact.Msg) []compact.Msg {
	if l.skills == nil {
		return msgs
	}
	loaded := map[string]bool{}
	for _, n := range l.skills.LoadedNames() {
		loaded[n] = true
	}
	out := make([]compact.Msg, 0, len(msgs)+len(loaded))
	for _, m := range msgs {
		if strings.HasPrefix(m.ID, "skill-") && !loaded[strings.TrimPrefix(m.ID, "skill-")] {
			continue // 预算挤掉的技能必须从上下文里下车，别留在历史里骗模型
		}
		out = append(out, m)
	}
	for _, n := range l.skills.LoadedNames() {
		id := "skill-" + n
		found := false
		for _, m := range out {
			if m.ID == id {
				found = true
				break
			}
		}
		if found {
			continue
		}
		out = append(out, compact.Msg{
			ID: id, Role: compact.RoleSystem, Kind: compact.KindText,
			Content: "技能正文 " + n + "：\n" + l.skills.Body(n), Pinned: true, Turn: -1,
		})
	}
	return out
}

// focusText 是收敛的检索依据：最后一条用户消息 + 当前计划标题。
// 用"最后一条用户输入"而不是整段历史，是因为意图会被后续轮次覆盖。
func focusText(msgs []compact.Msg, planText string) string {
	focus := ""
	for i := len(msgs) - 1; i >= 0; i-- {
		if msgs[i].Role == compact.RoleUser && msgs[i].Kind == compact.KindText {
			focus = msgs[i].Content
			break
		}
	}
	if planText != "" {
		focus += " " + firstLine(planText)
	}
	return focus
}

func firstLine(s string) string {
	if i := strings.IndexByte(s, '\n'); i >= 0 {
		return s[:i]
	}
	return s
}

func (l *Loop) schemaNamesFor(msgs []compact.Msg) ([]string, int) {
	all := l.reg.Names()
	if l.toolIndex == nil || l.toolK <= 0 {
		return all, len(all)
	}
	hits := l.toolIndex.TopK(focusText(msgs, ""), l.toolK)
	names := make([]string, 0, len(hits))
	for _, h := range hits {
		if _, ok := l.reg.Get(h.Doc.ID); ok {
			names = append(names, h.Doc.ID)
		}
	}
	return names, len(all)
}

func (l *Loop) schemasFor(msgs []compact.Msg) ([]string, int) {
	names, all := l.schemaNamesFor(msgs)
	return l.reg.SchemasFor(names), all
}

func (l *Loop) skillCatalog() []string {
	if l.skills == nil || l.skills.Catalog() == nil {
		return nil
	}
	return l.skills.Catalog().Describe()
}

func readOnlyInPlanMode(t tool.Tool) bool { return t.Risk == policy.R0 }

func askApprover(ctx context.Context, ap Approver, c *policy.Confirm) (bool, error) {
	if ap == nil {
		return false, fmt.Errorf("no approver: default deny")
	}
	if c == nil {
		return false, fmt.Errorf("需要确认但缺少确认信息")
	}
	return ap.Ask(ctx, *c)
}

func observationSummary(name string, r tool.Result) string {
	if !r.OK {
		return fmt.Sprintf("%s 失败：%s", name, r.Err)
	}
	raw, _ := json.Marshal(r.Data)
	s := fmt.Sprintf("%s → %s", name, string(raw))
	if r.Truncated {
		s = fmt.Sprintf("%s → [truncated artifact=%s] %s", name, r.ArtifactID, string(raw))
	}
	return s
}

func toolName(t *ToolCall) string {
	if t == nil {
		return ""
	}
	return t.Name
}

func argsOf(t *ToolCall) map[string]any {
	if t == nil {
		return nil
	}
	return t.Args
}

func targetOf(args map[string]any) string {
	for _, k := range []string{"path", "to", "url", "target"} {
		if v, ok := args[k]; ok {
			if s, ok := v.(string); ok && s != "" {
				return s
			}
		}
	}
	return ""
}

func strArg(args map[string]any, k string) string {
	if v, ok := args[k]; ok {
		if s, ok := v.(string); ok {
			return s
		}
	}
	return ""
}

func intArg(args map[string]any, k string) int {
	switch v := args[k].(type) {
	case int:
		return v
	case float64:
		return int(v)
	case json.Number:
		n, _ := v.Int64()
		return int(n)
	}
	return 0
}

func boolArg(args map[string]any, k string) bool {
	if v, ok := args[k].(bool); ok {
		return v
	}
	return false
}

func strSlice(v any) []string {
	switch raw := v.(type) {
	case []string:
		return raw
	case []any:
		out := make([]string, 0, len(raw))
		for _, it := range raw {
			if s, ok := it.(string); ok && s != "" {
				out = append(out, s)
			}
		}
		return out
	}
	return nil
}

func parseBatch(args map[string]any) ([]subagent.Spec, []string, error) {
	raw, ok := args["specs"].([]any)
	if !ok || len(raw) == 0 {
		return nil, nil, fmt.Errorf("specs 必须是非空数组")
	}
	var specs []subagent.Spec
	var prompts []string
	for i, item := range raw {
		m, ok := item.(map[string]any)
		if !ok {
			return nil, nil, fmt.Errorf("第 %d 个 spec 不是对象", i)
		}
		specs = append(specs, subagent.Spec{
			Name:          strArg(m, "name"),
			Tools:         strSlice(m["tools"]),
			Writes:        strSlice(m["writes"]),
			ReadOnly:      boolArg(m, "read_only"),
			MaxSteps:      intArg(m, "max_steps"),
			SummaryTokens: intArg(m, "summary_tokens"),
		})
		prompts = append(prompts, strArg(m, "prompt"))
	}
	return specs, prompts, nil
}

func writesOf(toolName string, args map[string]any) []string {
	switch toolName {
	case "fs.write":
		if p := strArg(args, "path"); p != "" {
			return []string{p}
		}
	}
	return nil
}

func todoOf(msgs []compact.Msg) string {
	for i := len(msgs) - 1; i >= 0; i-- {
		if msgs[i].Kind == compact.KindTodo {
			return strings.TrimPrefix(msgs[i].Content, "任务状态：\n")
		}
	}
	return ""
}

func mergeLayers(dst, add []string) []string {
	seen := map[string]bool{}
	for _, s := range dst {
		seen[s] = true
	}
	for _, s := range add {
		if !seen[s] {
			seen[s] = true
			dst = append(dst, s)
		}
	}
	return dst
}

func clipText(s string, n int) string {
	r := []rune(strings.TrimSpace(s))
	if len(r) <= n {
		return string(r)
	}
	return string(r[:n]) + "…"
}

// clipToTokens 按 token 上限截断：EstTokens 自带 +1 开销，所以 rune 上限要留出这 1 个 token，
// 否则 120 token 的约定会被算成 121。
func clipToTokens(s string, tokens int) string {
	if tokens <= 1 {
		tokens = 2
	}
	limit := (tokens - 1) * 4
	r := []rune(strings.TrimSpace(s))
	if len(r) <= limit {
		return string(r)
	}
	return string(r[:limit]) + "…"
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}
