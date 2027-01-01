// Package api 把 Manager 暴露成回环 HTTP 控制面，只做一件事：
// 把任务生命周期翻译成 MDXP 形状的 JSON。
//
// 为什么要翻译：存储层用的是内部状态名（active / done），而官方协议是
// queued|fetching_metadata|downloading|paused|seeding|finalizing|completed|error。
// 归一放在这一个入口做，TypeScript 协议层拿到的就是可直接 Zod 校验的形状，
// 也意味着这个引擎能被任何语言的前端复用，不必每个前端各抄一遍映射。
package api

import (
	"encoding/json"
	"log"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"strings"

	"motrix-engine/internal/manager"
	"motrix-engine/internal/store"
)

// Server 是控制面的处理器集合。
type Server struct {
	m     *manager.Manager
	st    *store.Store
	token string
}

// New 构造控制面；token 为空表示不校验（仅建议在回环地址上这么用）。
func New(m *manager.Manager, st *store.Store, token string) *Server {
	return &Server{m: m, st: st, token: token}
}

// taskView 是任务在协议里的形状（字段名照官方 task 契约）。
type taskView struct {
	ID         string  `json:"id"`
	Type       string  `json:"type"`
	Name       string  `json:"name"`
	Status     string  `json:"status"`
	Progress   float64 `json:"progress"`
	BytesDone  int64   `json:"bytesDone"`
	BytesTotal int64   `json:"bytesTotal"`
	SpeedBps   int64   `json:"speedBps"`
	EtaSec     int64   `json:"etaSec"`
	SaveDir    string  `json:"saveDir"`
	Error      *string `json:"error"`
	CreatedAt  int64   `json:"createdAt"`
	FinishedAt int64   `json:"finishedAt"`
	FinalPath  string  `json:"finalPath"`
}

// statusOut 把内部状态名映射为协议枚举。
func statusOut(s store.Status) string {
	switch s {
	case store.Active:
		return "downloading"
	case store.Done:
		return "completed"
	case store.Errored:
		return "error"
	default:
		return string(s) // queued / paused
	}
}

// nameOf 取展示名：显式文件名优先，其次 URL 路径末段，最后退回 URI。
func nameOf(t store.Task) string {
	if t.Filename != "" {
		return t.Filename
	}
	if u, err := url.Parse(t.URI); err == nil && u.Path != "" {
		if base := path.Base(u.Path); base != "." && base != "/" {
			if dec, err := url.PathUnescape(base); err == nil {
				return dec
			}
			return base
		}
	}
	return t.URI
}

func view(t store.Task) taskView {
	v := taskView{
		ID:         t.ID,
		Type:       t.Kind,
		Name:       nameOf(t),
		Status:     statusOut(t.Status),
		BytesDone:  t.Done,
		BytesTotal: t.Total,
		SpeedBps:   t.SpeedBps,
		SaveDir:    t.SaveDir,
		Error:      nil,
		CreatedAt:  t.Created * 1000, // 存储用秒，协议用毫秒
		FinalPath:  t.FinalPath,
	}
	if t.Error != "" {
		msg := t.Error
		v.Error = &msg
	}
	if t.Total > 0 {
		v.Progress = float64(t.Done) / float64(t.Total) * 100
		if v.Progress > 100 {
			v.Progress = 100
		}
	}
	if t.Status == store.Done || t.Status == store.Errored {
		v.FinishedAt = t.Updated * 1000
	}
	if t.SpeedBps > 0 && t.Total > t.Done {
		v.EtaSec = (t.Total - t.Done) / t.SpeedBps
	}
	return v
}

// Handler 返回带 token 校验的路由表。
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		writeText(w, http.StatusOK, "ok")
	})
	mux.HandleFunc("/stats", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, s.stats())
	})
	mux.HandleFunc("/tasks", s.tasks)
	mux.HandleFunc("/tasks/", s.task)
	return s.withAuth(mux)
}

// stats 输出官方 StatsResult 的五个字段（聚合在入口做，协议层就不用再算）。
func (s *Server) stats() map[string]any {
	list, err := s.st.List("", 5000, 0)
	if err != nil {
		return map[string]any{}
	}
	var speed int64
	var active, waiting, stopped int
	for _, t := range list {
		switch t.Status {
		case store.Active:
			active++
			speed += t.SpeedBps
		case store.Queued:
			waiting++
		default:
			stopped++
		}
	}
	return map[string]any{
		"totalDownloadSpeed": speed,
		"totalUploadSpeed":   0,
		"activeTasks":        active,
		"waitingTasks":       waiting,
		"stoppedTasks":       stopped,
	}
}

func (s *Server) withAuth(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.token != "" && r.Header.Get("Authorization") != "Bearer "+s.token {
			writeErr(w, http.StatusUnauthorized, "bad token")
			return
		}
		next.ServeHTTP(w, r)
	})
}

// tasks 处理 /tasks：POST 建任务，GET 列任务。
func (s *Server) tasks(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodPost:
		var req manager.AddRequest
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 256<<10)).Decode(&req); err != nil {
			writeErr(w, http.StatusBadRequest, "invalid json: "+err.Error())
			return
		}
		t, err := s.m.Add(req)
		if err != nil {
			writeErr(w, http.StatusBadRequest, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, view(t))
	case http.MethodGet:
		q := r.URL.Query()
		limit, _ := strconv.Atoi(q.Get("limit"))
		if limit <= 0 || limit > 500 {
			limit = 100
		}
		offset, _ := strconv.Atoi(q.Get("offset"))
		list, err := s.st.List(q.Get("status"), limit, offset)
		if err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
		out := make([]taskView, 0, len(list))
		for _, t := range list {
			out = append(out, view(t))
		}
		total, _ := s.st.Count()
		writeJSON(w, http.StatusOK, map[string]any{"tasks": out, "total": total})
	default:
		writeErr(w, http.StatusMethodNotAllowed, "method not allowed")
	}
}

// task 处理 /tasks/{id} 与 /tasks/{id}/{action}。
func (s *Server) task(w http.ResponseWriter, r *http.Request) {
	rest := strings.TrimPrefix(r.URL.Path, "/tasks/")
	parts := strings.Split(strings.Trim(rest, "/"), "/")
	if parts[0] == "" {
		writeErr(w, http.StatusNotFound, "missing id")
		return
	}
	id := parts[0]
	action := ""
	if len(parts) > 1 {
		action = parts[1]
	}

	switch {
	case r.Method == http.MethodGet && action == "":
		t, err := s.st.Get(id)
		if err != nil {
			writeErr(w, http.StatusNotFound, "task not found: "+id)
			return
		}
		writeJSON(w, http.StatusOK, view(t))
	case r.Method == http.MethodDelete && action == "":
		delFiles := r.URL.Query().Get("deleteFiles") == "1" || r.URL.Query().Get("deleteFiles") == "true"
		if err := s.m.Remove(id, delFiles); err != nil {
			writeErr(w, http.StatusInternalServerError, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, map[string]string{"removed": id})
	case r.Method == http.MethodPost && action == "pause":
		if err := s.m.Pause(id); err != nil {
			writeErr(w, http.StatusBadRequest, err.Error())
			return
		}
		s.writeTask(w, id)
	case r.Method == http.MethodPost && action == "resume":
		if err := s.m.Resume(id); err != nil {
			writeErr(w, http.StatusBadRequest, err.Error())
			return
		}
		s.writeTask(w, id)
	default:
		writeErr(w, http.StatusNotFound, "no such route")
	}
}

func (s *Server) writeTask(w http.ResponseWriter, id string) {
	t, err := s.st.Get(id)
	if err != nil {
		writeErr(w, http.StatusNotFound, "task not found: "+id)
		return
	}
	writeJSON(w, http.StatusOK, view(t))
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("content-type", "application/json")
	w.WriteHeader(code)
	if err := json.NewEncoder(w).Encode(v); err != nil {
		log.Printf("write json: %v", err)
	}
}

func writeText(w http.ResponseWriter, code int, s string) {
	w.Header().Set("content-type", "text/plain; charset=utf-8")
	w.WriteHeader(code)
	_, _ = w.Write([]byte(s))
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}
