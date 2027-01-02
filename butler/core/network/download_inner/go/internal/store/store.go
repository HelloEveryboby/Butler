// Package store 是任务持久化层：纯 Go SQLite（modernc，无 cgo），不用 better-sqlite3。
//
// 设计取舍（对齐 Motrix 2 的 schema 6 思路）：
//   - 任务 id 由调用方生成，必须在插入失败时回错，不能静默吞掉——探针阶段踩过这个坑：
//     两次 add 撞主键，Exec 的 error 被忽略，task/list 只回 1 条，用户看到"加了两条只下一条"。
//   - schema 版本落在 meta 表，升级走显式迁移，旧库必须能读。
package store

import (
	"database/sql"
	"errors"
	"fmt"
	"sync"
	"time"

	_ "modernc.org/sqlite"
)

const schemaVersion = 2

// Status 是任务状态机。合法迁移见 Valid 表。
type Status string

const (
	Queued  Status = "queued"
	Active  Status = "active"
	Paused  Status = "paused"
	Done    Status = "done"
	Errored Status = "error"
)

var valid = map[Status][]Status{
	Queued:  {Active, Errored, Paused},
	Active:  {Paused, Done, Errored},
	Paused:  {Active, Errored, Queued},
	Done:    {},
	Errored: {Queued, Active},
}

// CanTransition 返回状态迁移是否合法，非法迁移必须拒绝写入。
func CanTransition(from, to Status) bool {
	for _, s := range valid[from] {
		if s == to {
			return true
		}
	}
	return false
}

// Task 是一条下载任务。
type Task struct {
	ID          string `json:"id"`
	Kind        string `json:"kind"` // http | ftp | magnet
	URI         string `json:"uri"`
	Filename    string `json:"filename"`
	SaveDir     string `json:"saveDir"`
	Status      Status `json:"status"`
	Total       int64  `json:"total"`
	Done        int64  `json:"done"`
	Error       string `json:"error,omitempty"`
	Connections int    `json:"connections"`
	SpeedBps    int64  `json:"speedBps"`
	FinalPath   string `json:"finalPath"`
	Created     int64  `json:"created"`
	Updated     int64  `json:"updated"`
}

// Store 包装一个 SQLite 连接；Mu 保护 status/进度这类读改写序列。
type Store struct {
	db *sql.DB
	Mu sync.Mutex
}

// Open 打开（必要时创建）数据库并跑迁移。
func Open(path string) (*Store, error) {
	db, err := sql.Open("sqlite", path+"?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)")
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1) // WAL + 单写者：任务写序简单，不需要连接池
	s := &Store{db: db}
	if err := s.migrate(); err != nil {
		db.Close()
		return nil, err
	}
	return s, nil
}

func (s *Store) migrate() error {
	if _, err := s.db.Exec(`CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)`); err != nil {
		return err
	}
	var v string
	err := s.db.QueryRow(`SELECT v FROM meta WHERE k='schema'`).Scan(&v)
	if errors.Is(err, sql.ErrNoRows) {
		v = "0"
	} else if err != nil {
		return err
	}
	if _, err := s.db.Exec(`CREATE TABLE IF NOT EXISTS task(
		id TEXT PRIMARY KEY,
		kind TEXT NOT NULL,
		uri TEXT NOT NULL,
		filename TEXT DEFAULT '',
		save_dir TEXT NOT NULL,
		status TEXT NOT NULL,
		total INTEGER DEFAULT 0,
		done INTEGER DEFAULT 0,
		err TEXT DEFAULT '',
		connections INTEGER DEFAULT 8,
		created INTEGER NOT NULL,
		updated INTEGER NOT NULL,
		speed_bps INTEGER NOT NULL DEFAULT 0,
		final_path TEXT NOT NULL DEFAULT '')`); err != nil {
		return err
	}
	// 旧库（schema 1）缺这两列：显式补，不做破坏性重建。
	if err := s.ensureColumns(); err != nil {
		return err
	}
	if v == fmt.Sprint(schemaVersion) {
		return nil
	}
	_, err = s.db.Exec(`INSERT INTO meta(k,v) VALUES('schema',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v`,
		fmt.Sprint(schemaVersion))
	return err
}

// ensureColumns 给老库补列；已有列不动。
func (s *Store) ensureColumns() error {
	want := []struct{ name, def string }{
		{"speed_bps", "INTEGER NOT NULL DEFAULT 0"},
		{"final_path", "TEXT NOT NULL DEFAULT ''"},
	}
	rows, err := s.db.Query(`PRAGMA table_info(task)`)
	if err != nil {
		return err
	}
	have := map[string]bool{}
	for rows.Next() {
		var cid, notnull, pk int
		var name, typ string
		var dflt any
		if err := rows.Scan(&cid, &name, &typ, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		have[name] = true
	}
	rows.Close()
	for _, c := range want {
		if have[c.name] {
			continue
		}
		if _, err := s.db.Exec(`ALTER TABLE task ADD COLUMN ` + c.name + ` ` + c.def); err != nil {
			return fmt.Errorf("add column %s: %w", c.name, err)
		}
	}
	return nil
}

// Close 关闭连接。
func (s *Store) Close() error { return s.db.Close() }

// Insert 写入新任务。id 冲突必须回错——静默丢任务是明确禁止的失败模式。
func (s *Store) Insert(t Task) error {
	now := time.Now().Unix()
	if t.Created == 0 {
		t.Created = now
	}
	t.Updated = now
	if t.Status == "" {
		t.Status = Queued
	}
	_, err := s.db.Exec(`INSERT INTO task(id,kind,uri,filename,save_dir,status,total,done,err,connections,created,updated,speed_bps,final_path)
		VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
		t.ID, t.Kind, t.URI, t.Filename, t.SaveDir, string(t.Status), t.Total, t.Done, t.Error,
		t.Connections, t.Created, t.Updated, t.SpeedBps, t.FinalPath)
	if err != nil {
		return fmt.Errorf("insert task %q: %w", t.ID, err)
	}
	return nil
}

// SetStatus 做状态校验后更新，非法迁移返回错误而不是硬写。
func (s *Store) SetStatus(id string, to Status, errMsg string) error {
	s.Mu.Lock()
	defer s.Mu.Unlock()
	var cur string
	if err := s.db.QueryRow(`SELECT status FROM task WHERE id=?`, id).Scan(&cur); err != nil {
		return fmt.Errorf("task %q: %w", id, err)
	}
	if Status(cur) != to && !CanTransition(Status(cur), to) {
		return fmt.Errorf("illegal transition %s -> %s for %q", cur, to, id)
	}
	_, err := s.db.Exec(`UPDATE task SET status=?, err=?, updated=? WHERE id=?`,
		string(to), errMsg, time.Now().Unix(), id)
	return err
}

// Progress 更新已完成字节、总量与瞬时速度（下载中高频调用）。
func (s *Store) Progress(id string, done, total, speedBps int64) error {
	_, err := s.db.Exec(`UPDATE task SET done=?, total=?, speed_bps=?, updated=? WHERE id=?`,
		done, total, speedBps, time.Now().Unix(), id)
	return err
}

// SetFinalPath 记录最终落盘路径（完成后一次）。
func (s *Store) SetFinalPath(id, p string) error {
	_, err := s.db.Exec(`UPDATE task SET final_path=?, updated=? WHERE id=?`, p, time.Now().Unix(), id)
	return err
}

// Reset 把任务退回 queued 并清掉速度/错误，供 resume 使用。
func (s *Store) Reset(id string) error {
	_, err := s.db.Exec(`UPDATE task SET status=?, err='', speed_bps=0, updated=? WHERE id=?`,
		string(Queued), time.Now().Unix(), id)
	return err
}

// Get 取一条任务。
func (s *Store) Get(id string) (Task, error) {
	var t Task
	var st string
	err := s.db.QueryRow(`SELECT id,kind,uri,filename,save_dir,status,total,done,err,connections,created,updated,speed_bps,final_path
		FROM task WHERE id=?`, id).Scan(&t.ID, &t.Kind, &t.URI, &t.Filename, &t.SaveDir, &st,
		&t.Total, &t.Done, &t.Error, &t.Connections, &t.Created, &t.Updated, &t.SpeedBps, &t.FinalPath)
	t.Status = Status(st)
	return t, err
}

// List 按创建时间倒序列出，可按状态过滤。
func (s *Store) List(status string, limit, offset int) ([]Task, error) {
	q := `SELECT id,kind,uri,filename,save_dir,status,total,done,err,connections,created,updated,speed_bps,final_path FROM task`
	args := []any{}
	if status != "" {
		q += ` WHERE status=?`
		args = append(args, status)
	}
	q += ` ORDER BY created DESC, id DESC LIMIT ? OFFSET ?`
	args = append(args, limit, offset)
	rows, err := s.db.Query(q, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Task{}
	for rows.Next() {
		var t Task
		var st string
		if err := rows.Scan(&t.ID, &t.Kind, &t.URI, &t.Filename, &t.SaveDir, &st,
			&t.Total, &t.Done, &t.Error, &t.Connections, &t.Created, &t.Updated, &t.SpeedBps, &t.FinalPath); err != nil {
			return nil, err
		}
		t.Status = Status(st)
		out = append(out, t)
	}
	return out, rows.Err()
}

// Count 返回任务总数（协议里的 total 字段）。
func (s *Store) Count() (int, error) {
	var n int
	err := s.db.QueryRow(`SELECT COUNT(*) FROM task`).Scan(&n)
	return n, err
}

// Delete 删除任务记录（文件由引擎侧负责）。
func (s *Store) Delete(id string) error {
	_, err := s.db.Exec(`DELETE FROM task WHERE id=?`, id)
	return err
}

// Unfinished 返回未完成任务，用于进程重启后恢复队列。
func (s *Store) Unfinished() ([]Task, error) {
	rows, err := s.db.Query(`SELECT id,kind,uri,filename,save_dir,status,total,done,err,connections,created,updated,speed_bps,final_path
		FROM task WHERE status IN ('queued','active','paused') ORDER BY created`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Task{}
	for rows.Next() {
		var t Task
		var st string
		if err := rows.Scan(&t.ID, &t.Kind, &t.URI, &t.Filename, &t.SaveDir, &st,
			&t.Total, &t.Done, &t.Error, &t.Connections, &t.Created, &t.Updated, &t.SpeedBps, &t.FinalPath); err != nil {
			return nil, err
		}
		t.Status = Status(st)
		out = append(out, t)
	}
	return out, rows.Err()
}
