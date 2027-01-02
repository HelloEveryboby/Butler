// Package session 实现追加式轨迹存储与 resume / fork / rewind。
// 存储布局：<root>/sessions/<sessionKey>/<runID>.jsonl，只追加，一行一条事件。
package session

import (
	"bufio"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"butler.dev/harness/internal/event"
)

type Store struct {
	root string
	mu   sync.Mutex
}

func Open(root string) (*Store, error) {
	for _, d := range []string{"sessions", "plans", "artifacts"} {
		if err := os.MkdirAll(filepath.Join(root, d), 0o755); err != nil {
			return nil, err
		}
	}
	return &Store{root: root}, nil
}

func (s *Store) Root() string { return s.root }

func (s *Store) dir(sessionKey string) string {
	if sessionKey == "" {
		sessionKey = "default"
	}
	// sessionKey 里的冒号（如 telegram:123）不能进路径
	sessionKey = strings.NewReplacer(":", "_", "/", "_", "\\", "_").Replace(sessionKey)
	return filepath.Join(s.root, "sessions", sessionKey)
}

func (s *Store) filePath(sessionKey, runID string) string {
	return filepath.Join(s.dir(sessionKey), runID+".jsonl")
}

// Find 在所有会话目录里找某个 runID 的轨迹文件。
func (s *Store) Find(runID string) (string, error) {
	matches, err := filepath.Glob(filepath.Join(s.root, "sessions", "*", runID+".jsonl"))
	if err != nil {
		return "", err
	}
	if len(matches) == 0 {
		return "", fmt.Errorf("session: run %q not found under %s", runID, s.root)
	}
	return matches[0], nil
}

// Append 追加一条事件：分配 seq、接上 hash 链、落盘并返回封好的事件。
func (s *Store) Append(runID, sessionKey string, e event.Event) (event.Event, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	p := s.filePath(sessionKey, runID)
	evs, err := readFile(p)
	if err != nil {
		return event.Event{}, err
	}
	var prev string
	var seq int64
	if n := len(evs); n > 0 {
		prev = evs[n-1].Hash
		seq = evs[n-1].Seq + 1
	}
	e.RunID = runID
	e.Seal(prev, seq, time.Now())

	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return event.Event{}, err
	}
	f, err := os.OpenFile(p, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return event.Event{}, err
	}
	defer f.Close()
	line, err := json.Marshal(e)
	if err != nil {
		return event.Event{}, err
	}
	if _, err := f.Write(append(line, '\n')); err != nil {
		return event.Event{}, err
	}
	return e, f.Sync()
}

func readFile(p string) ([]event.Event, error) {
	f, err := os.Open(p)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}
	defer f.Close()
	var out []event.Event
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 0, 64*1024), 8*1024*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		var e event.Event
		if err := json.Unmarshal([]byte(line), &e); err != nil {
			return nil, fmt.Errorf("session: bad line in %s: %w", p, err)
		}
		out = append(out, e)
	}
	return out, sc.Err()
}

// Load 读回整条轨迹并校验 hash 链。
func (s *Store) Load(runID string) ([]event.Event, error) {
	p, err := s.Find(runID)
	if err != nil {
		return nil, err
	}
	evs, err := readFile(p)
	if err != nil {
		return nil, err
	}
	if err := event.VerifyChain(evs); err != nil {
		return nil, err
	}
	return evs, nil
}

// List 返回所有 runID，按最后事件时间倒序。
func (s *Store) List() ([]string, error) {
	matches, err := filepath.Glob(filepath.Join(s.root, "sessions", "*", "*.jsonl"))
	if err != nil {
		return nil, err
	}
	type entry struct {
		id string
		ts int64
	}
	var entries []entry
	for _, m := range matches {
		id := strings.TrimSuffix(filepath.Base(m), ".jsonl")
		var ts int64
		if evs, err := readFile(m); err == nil && len(evs) > 0 {
			ts = evs[len(evs)-1].Ts
		}
		entries = append(entries, entry{id: id, ts: ts})
	}
	sort.Slice(entries, func(i, j int) bool { return entries[i].ts > entries[j].ts })
	out := make([]string, 0, len(entries))
	for _, e := range entries {
		out = append(out, e.id)
	}
	return out, nil
}

// Fork 从 atSeq 处复制出一条新轨迹（含 atSeq 这一条），新 runID 另行下发。
func (s *Store) Fork(runID string, atSeq int64) (string, error) {
	evs, err := s.Load(runID)
	if err != nil {
		return "", err
	}
	if atSeq < 0 || atSeq >= int64(len(evs)) {
		return "", fmt.Errorf("session: fork at seq %d out of range [0,%d)", atSeq, len(evs)+0)
	}
	sessionKey := sessionKeyOf(evs)
	newID := NewRunID()
	p := s.filePath(sessionKey, newID)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return "", err
	}
	var prev string
	var b strings.Builder
	for i := 0; i <= int(atSeq); i++ {
		e := evs[i]
		e.RunID = newID
		e.Seal(prev, int64(i), time.Now())
		prev = e.Hash
		line, err := json.Marshal(e)
		if err != nil {
			return "", err
		}
		b.Write(line)
		b.WriteByte('\n')
	}
	if err := os.WriteFile(p, []byte(b.String()), 0o644); err != nil {
		return "", err
	}
	_, err = s.Append(newID, sessionKey, event.Event{
		Kind:    event.ForkCreated,
		Payload: event.MustPayload(map[string]any{"source_run": runID, "at_seq": atSeq}),
	})
	if err != nil {
		return "", err
	}
	return newID, nil
}

// RewindResult 说明 rewind 的边界：对话回到 toSeq，但文件系统副作用不回滚。
type RewindResult struct {
	RunID             string   `json:"run_id"`
	ToSeq             int64    `json:"to_seq"`
	UndeclaredChanges []string `json:"undeclared_changes"`
}

// Rewind 把对话状态退到 toSeq，并列出之后发生过的、不会被自动回滚的写入。
func (s *Store) Rewind(runID string, toSeq int64) (*RewindResult, error) {
	evs, err := s.Load(runID)
	if err != nil {
		return nil, err
	}
	if toSeq < 0 || toSeq >= int64(len(evs)) {
		return nil, fmt.Errorf("session: rewind to seq %d out of range [0,%d)", toSeq, len(evs))
	}
	changed := map[string]bool{}
	for _, e := range evs[toSeq+1:] {
		if e.Kind != event.ToolResult {
			continue
		}
		var p struct {
			Writes []string `json:"writes"`
			Tool   string   `json:"tool"`
		}
		if json.Unmarshal(e.Payload, &p) != nil {
			continue
		}
		for _, w := range p.Writes {
			if w != "" {
				changed[w] = true
			}
		}
	}
	list := make([]string, 0, len(changed))
	for w := range changed {
		list = append(list, w)
	}
	sort.Strings(list)

	res := &RewindResult{RunID: runID, ToSeq: toSeq, UndeclaredChanges: list}
	_, err = s.Append(runID, sessionKeyOf(evs), event.Event{
		Kind:    event.RewindApplied,
		Payload: event.MustPayload(res),
	})
	if err != nil {
		return nil, err
	}
	return res, nil
}

func sessionKeyOf(evs []event.Event) string {
	for _, e := range evs {
		if e.Kind != event.RunStarted {
			continue
		}
		var p struct {
			SessionKey string `json:"session_key"`
		}
		if json.Unmarshal(e.Payload, &p) == nil && p.SessionKey != "" {
			return p.SessionKey
		}
	}
	return "default"
}

// NewRunID 生成短、可读、无依赖的 runID。
func NewRunID() string {
	var b [8]byte
	if _, err := rand.Read(b[:]); err != nil {
		return fmt.Sprintf("run%d", time.Now().UnixNano())
	}
	return "run-" + hex.EncodeToString(b[:])
}
