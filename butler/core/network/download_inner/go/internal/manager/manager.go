// Package manager 把 store / engine / safety 串成任务生命周期：
// 校验 → 落库 → 起 goroutine 下载 → 进度回写 → 状态迁移 → 暂停/恢复/删除。
package manager

import (
	"log"
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"

	"motrix-engine/internal/engine"
	"motrix-engine/internal/safety"
	"motrix-engine/internal/store"
)

// AddRequest 是新建任务需要的字段。
type AddRequest struct {
	URIs        []string          `json:"uris"`
	SaveDir     string            `json:"saveDir"`
	Filename    string            `json:"filename,omitempty"`
	Headers     map[string]string `json:"headers,omitempty"`
	Connections int               `json:"connections,omitempty"`
	MaxRate     int64             `json:"maxRate,omitempty"`
}

type job struct {
	cancel context.CancelFunc
	done   chan struct{} // goroutine 真正退出后关闭
	task   store.Task
}

// Manager 持有运行中的任务句柄。
type Manager struct {
	st      *store.Store
	policy  safety.Policy
	ctlDir  string
	maxConc int

	mu   sync.Mutex
	jobs map[string]*job
	sem  chan struct{}
}

// New 构造管理器；ctlDir 放断点续传控制文件。
func New(st *store.Store, policy safety.Policy, ctlDir string, maxConcurrent int) *Manager {
	if maxConcurrent <= 0 {
		maxConcurrent = 4
	}
	if err := os.MkdirAll(ctlDir, 0o755); err != nil {
		_ = err
	}
	return &Manager{st: st, policy: policy, ctlDir: ctlDir, maxConc: maxConcurrent,
		jobs: map[string]*job{}, sem: make(chan struct{}, maxConcurrent)}
}

// Add 校验参数 → 落库 → 异步启动。校验失败不落库，错误原样上抛。
func (m *Manager) Add(req AddRequest) (store.Task, error) {
	if len(req.URIs) == 0 {
		return store.Task{}, errors.New("no uri provided")
	}
	uri := req.URIs[0]
	kind := "http"
	switch {
	case len(uri) > 7 && uri[:7] == "magnet:":
		kind = "magnet"
	case len(uri) > 3 && (uri[:3] == "ftp"):
		kind = "ftp"
	}
	dir, err := m.policy.CheckDir(req.SaveDir)
	if err != nil {
		return store.Task{}, err
	}
	if req.Filename != "" {
		if err := m.policy.CheckName(req.Filename); err != nil {
			return store.Task{}, err
		}
	}
	if err := m.policy.CheckHeaders(req.Headers); err != nil {
		return store.Task{}, err
	}
	conn := req.Connections
	if conn <= 0 {
		conn = 8
	}
	if conn > 16 {
		conn = 16
	}
	t := store.Task{
		ID:          newID(),
		Kind:        kind,
		URI:         uri,
		Filename:    req.Filename,
		SaveDir:     dir,
		Status:      store.Queued,
		Connections: conn,
	}
	if err := m.st.Insert(t); err != nil {
		return store.Task{}, err
	}
	if kind == "magnet" {
		// BT 引擎不在本轮范围：明确标记为不支持，而不是假装排队。
		_ = m.st.SetStatus(t.ID, store.Errored, "magnet/BT engine not implemented in this build")
		return m.st.Get(t.ID)
	}
	m.start(t, req.Headers, req.MaxRate)
	return m.st.Get(t.ID)
}

// stopJob 取消并**等待**该任务的下载 goroutine 真正退出。
// 只 cancel 不等待是错的：暂停后立刻 resume 会让两个下载实例同时写同一份控制文件与同一个
// 文件句柄，实测表现为速度只剩 1/7、done 虚高、状态卡在 active、控制文件删不掉。
func (m *Manager) stopJob(id string) {
	m.mu.Lock()
	j := m.jobs[id]
	m.mu.Unlock()
	if j == nil {
		return
	}
	j.cancel()
	select {
	case <-j.done:
	case <-time.After(5 * time.Second):
	}
}

func (m *Manager) start(t store.Task, headers map[string]string, maxRate int64) {
	m.stopJob(t.ID) // 同一任务不允许两个下载实例并存
	ctx, cancel := context.WithCancel(context.Background())
	j := &job{cancel: cancel, done: make(chan struct{}), task: t}
	m.mu.Lock()
	m.jobs[t.ID] = j
	m.mu.Unlock()

	go func() {
		defer close(j.done)
		m.sem <- struct{}{}
		defer func() { <-m.sem }()

		defer func() {
			cancel()
			m.mu.Lock()
			if m.jobs[t.ID] == j {
				delete(m.jobs, t.ID)
			}
			m.mu.Unlock()
		}()

		if err := m.st.SetStatus(t.ID, store.Active, ""); err != nil {
			log.Printf("task %s: 置为 active 失败: %v", t.ID, err)
		}
		opt := engine.Options{
			URI:         t.URI,
			SaveDir:     t.SaveDir,
			Filename:    t.Filename,
			Connections: t.Connections,
			MaxRate:     maxRate,
			Headers:     headers,
		}
		// 速度自己算：引擎只报累计字节，速率在回写这一层采样，避免引擎关心展示语义。
		var lastAt time.Time
		var lastDone int64
		res, err := engine.Download(ctx, opt, filepath.Join(m.ctlDir, t.ID+".ctl"),
			func(done, total int64) {
				now := time.Now()
				var speed int64
				if !lastAt.IsZero() {
					if dt := now.Sub(lastAt).Seconds(); dt > 0.2 {
						speed = int64(float64(done-lastDone) / dt)
						lastAt, lastDone = now, done
					}
				} else {
					lastAt, lastDone = now, done
				}
				_ = m.st.Progress(t.ID, done, total, speed)
			})
		if err != nil {
			if errors.Is(err, context.Canceled) {
				_ = m.st.SetStatus(t.ID, store.Paused, "paused by user")
				return
			}
			_ = m.st.SetStatus(t.ID, store.Errored, err.Error())
			return
		}
		if err := m.st.Progress(t.ID, res.Total, res.Total, 0); err != nil {
			log.Printf("task %s: 写完成进度失败: %v", t.ID, err)
		}
		if err := m.st.SetFinalPath(t.ID, res.Path); err != nil {
			log.Printf("task %s: 写最终路径失败: %v", t.ID, err)
		}
		if err := m.st.SetStatus(t.ID, store.Done, ""); err != nil {
			log.Printf("task %s: 置为 done 失败: %v", t.ID, err)
		}
	}()
}

// Pause 取消运行中的下载；控制文件保留，可续传。
func (m *Manager) Pause(id string) error {
	t, err := m.st.Get(id)
	if err != nil {
		return err
	}
	if t.Status != store.Active && t.Status != store.Queued {
		return fmt.Errorf("cannot pause task in status %s", t.Status)
	}
	m.mu.Lock()
	running := m.jobs[id] != nil
	m.mu.Unlock()
	if running {
		m.stopJob(id) // 等到真正退出，状态由 goroutine 写成 paused
		return nil
	}
	return m.st.SetStatus(id, store.Paused, "paused before start")
}

// Resume 从控制文件续传。
func (m *Manager) Resume(id string) error {
	t, err := m.st.Get(id)
	if err != nil {
		return err
	}
	if t.Status != store.Paused && t.Status != store.Errored {
		return fmt.Errorf("cannot resume task in status %s", t.Status)
	}
	if err := m.st.SetStatus(id, store.Queued, ""); err != nil {
		return err
	}
	t.Status = store.Queued
	m.start(t, nil, 0)
	return nil
}

// Remove 删除任务记录，可选删文件。
func (m *Manager) Remove(id string, deleteFiles bool) error {
	m.stopJob(id)
	if deleteFiles {
		if t, err := m.st.Get(id); err == nil && t.FinalPath != "" {
			_ = os.Remove(t.FinalPath)
		}
	}
	_ = os.Remove(filepath.Join(m.ctlDir, id+".ctl"))
	return m.st.Delete(id)
}

// Stats 汇总速度与任务数。
func (m *Manager) Stats() map[string]any {
	tasks, _ := m.st.List("", 1000, 0)
	var active int
	var done int64
	var total int64
	for _, t := range tasks {
		if t.Status == store.Active {
			active++
		}
		if t.Status == store.Done {
			done++
		}
		total += t.Total
	}
	m.mu.Lock()
	running := len(m.jobs)
	m.mu.Unlock()
	return map[string]any{
		"tasks": len(tasks), "active": active, "completed": done,
		"running": running, "totalBytes": total, "maxConcurrent": m.maxConc,
		"at": time.Now().Unix(),
	}
}

// Recover 在进程启动时恢复未完成任务（对齐 Motrix "重启后任务恢复"的行为）。
func (m *Manager) Recover() int {
	tasks, err := m.st.Unfinished()
	if err != nil {
		return 0
	}
	n := 0
	for _, t := range tasks {
		if t.Kind == "magnet" {
			continue
		}
		if t.Status == store.Active {
			_ = m.st.SetStatus(t.ID, store.Queued, "")
			t.Status = store.Queued
		}
		if t.Status == store.Queued {
			m.start(t, nil, 0)
			n++
		}
	}
	return n
}

func newID() string {
	return fmt.Sprintf("t%d", time.Now().UnixNano())
}
