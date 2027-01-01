// Package event 定义 harness 的唯一事实来源：事件。
// 规则：loop 只产出结构化事件，任何界面都是订阅者，不允许在 loop 内做渲染。
package event

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sync"
	"sync/atomic"
	"time"
)

// Kind 是事件类型。新增类型必须同时更新 tools/validate_events.py 的枚举，
// 否则 Python 侧的格式基准会拒绝整条轨迹。
type Kind string

const (
	RunStarted        Kind = "run_started"
	RunResumed        Kind = "run_resumed"
	StepStarted       Kind = "step_started"
	ModelRequest      Kind = "model_request"
	ModelResponse     Kind = "model_response"
	ToolProposed      Kind = "tool_proposed"
	ToolDenied        Kind = "tool_denied"
	ToolResult        Kind = "tool_result"
	ApprovalRequested Kind = "approval_requested"
	ApprovalResolved  Kind = "approval_resolved"
	ContextCompacted  Kind = "context_compacted"
	PlanWritten       Kind = "plan_written"
	StepInterrupted   Kind = "step_interrupted"
	HookRan           Kind = "hook_ran"
	PlanModeEntered   Kind = "plan_mode_entered"
	PlanModeExited    Kind = "plan_mode_exited"
	SkillLoaded       Kind = "skill_loaded"
	SubagentStarted   Kind = "subagent_started"
	SubagentFinished  Kind = "subagent_finished"
	RewindApplied     Kind = "rewind_applied"
	ForkCreated       Kind = "fork_created"
	RunFinished       Kind = "run_finished"
)

// Terminal 表示该事件可以收尾一个 step（用于崩溃后判断哪一步还在飞）。
func (k Kind) Terminal() bool {
	switch k {
	case ToolResult, ToolDenied, StepInterrupted, RunFinished:
		return true
	}
	return false
}

// Event 是追加式轨迹里的一行。Hash 链住上一条，任何篡改都会在 Verify 时暴露。
type Event struct {
	RunID    string          `json:"run_id"`
	Seq      int64           `json:"seq"`
	StepID   string          `json:"step_id"`
	Kind     Kind            `json:"kind"`
	Ts       int64           `json:"ts"`
	Payload  json.RawMessage `json:"payload"`
	PrevHash string          `json:"prev_hash"`
	Hash     string          `json:"hash"`
}

func (e Event) computeHash() string {
	h := sha256.New()
	fmt.Fprintf(h, "%s|%d|%s|%s|%s|%s", e.RunID, e.Seq, e.StepID, string(e.Kind), e.PrevHash, string(e.Payload))
	return hex.EncodeToString(h.Sum(nil))
}

// Seal 填入 seq / prev_hash / ts 并计算 hash。由 session.Store 调用，业务层不得自填。
func (e *Event) Seal(prev string, seq int64, now time.Time) {
	// payload 归一化：nil 与 JSON null 必须在内存和落盘后算出同一个 hash
	if len(e.Payload) == 0 {
		e.Payload = json.RawMessage("null")
	}
	e.Seq = seq
	e.PrevHash = prev
	e.Ts = now.UnixMilli()
	e.Hash = e.computeHash()
}

// Verify 校验本条事件自身完整性（不含与上一条的衔接，衔接由 VerifyChain 做）。
func (e Event) Verify() error {
	if got := e.computeHash(); got != e.Hash {
		return fmt.Errorf("event run=%s seq=%d kind=%s: hash mismatch", e.RunID, e.Seq, e.Kind)
	}
	return nil
}

// VerifyChain 校验整条轨迹：seq 连续、prev_hash 衔接、每条 hash 自洽。
func VerifyChain(evs []Event) error {
	for i, e := range evs {
		if e.Seq != int64(i) {
			return fmt.Errorf("event run=%s: seq gap at index %d, got seq=%d", e.RunID, i, e.Seq)
		}
		if i > 0 && e.PrevHash != evs[i-1].Hash {
			return fmt.Errorf("event run=%s seq=%d: prev_hash does not chain", e.RunID, e.Seq)
		}
		if err := e.Verify(); err != nil {
			return err
		}
	}
	return nil
}

// Bus 是进程内事件总线。订阅者慢就丢自己的事件，绝不阻塞 loop——
// 这是"多表面（TUI/手机/语音/穿戴）同时订阅"的前提。
type Bus struct {
	mu    sync.RWMutex
	subs  map[uint64]chan Event
	next  uint64
	drops int64
}

func NewBus() *Bus { return &Bus{subs: map[uint64]chan Event{}} }

func (b *Bus) Subscribe(buffer int) (<-chan Event, func()) {
	if buffer <= 0 {
		buffer = 256
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	id := atomic.AddUint64(&b.next, 1)
	ch := make(chan Event, buffer)
	b.subs[id] = ch
	return ch, func() {
		b.mu.Lock()
		defer b.mu.Unlock()
		if c, ok := b.subs[id]; ok {
			delete(b.subs, id)
			close(c)
		}
	}
}

func (b *Bus) Publish(e Event) {
	b.mu.RLock()
	defer b.mu.RUnlock()
	for _, ch := range b.subs {
		select {
		case ch <- e:
		default:
			atomic.AddInt64(&b.drops, 1)
		}
	}
}

func (b *Bus) Subscribers() int {
	b.mu.RLock()
	defer b.mu.RUnlock()
	return len(b.subs)
}

func (b *Bus) Drops() int64 { return atomic.LoadInt64(&b.drops) }

// MustPayload 把任意结构塞进 Payload；塞不进去属于编程错误，直接 panic。
func MustPayload(v any) json.RawMessage {
	raw, err := json.Marshal(v)
	if err != nil {
		panic("event: payload must be marshalable: " + err.Error())
	}
	return raw
}
