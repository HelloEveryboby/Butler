// Package tool 实现工具契约与结果截断。
// 契约比工具数量重要：schema、风险档、幂等、网络需求、输出上限缺一不可。
package tool

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"

	"butler.dev/harness/internal/policy"
)

type RunFunc func(ctx context.Context, args map[string]any) (data map[string]any, writes []string, err error)

type Tool struct {
	Name           string
	Description    string
	Risk           policy.Risk
	Idempotent     bool
	NeedsNetwork   bool
	MaxOutputBytes int
	InputSchema    string
	Run            RunFunc
}

// Denied 表示"工具自己拒绝执行"：命令根本没有跑，不等于执行失败。
// 必须与普通错误区分开——拒绝要落 tool_denied（渲染成拦截卡片），
// 失败要落 tool_result（渲染成失败结果）。混在一起，回放时就分不清
// "当时是拦下来了"还是"跑了但报错"，安全审计会得出错误结论。
type Denied struct {
	Rule   string
	Effect string
	Reason string
}

func (d *Denied) Error() string {
	if d.Rule == "" {
		return d.Reason
	}
	return d.Rule + "：" + d.Reason
}

func (d *Denied) EffectName() string {
	if d.Effect == "" {
		return "denied"
	}
	return d.Effect
}

type Result struct {
	OK         bool           `json:"ok"`
	Data       map[string]any `json:"data,omitempty"`
	Truncated  bool           `json:"truncated"`
	ArtifactID string         `json:"artifact_id,omitempty"`
	Bytes      int            `json:"bytes"`
	Writes     []string       `json:"writes,omitempty"`
	Err        string         `json:"err,omitempty"`
	// Denied 非空说明这次调用被工具自身拦下，调用方应记成"拒绝"而不是"结果"
	Denied *Denied `json:"-"`
}

type ArtifactStore struct{ dir string }

func NewArtifactStore(dir string) *ArtifactStore { return &ArtifactStore{dir: dir} }

func (a *ArtifactStore) Save(runID string, data []byte) (string, error) {
	d := filepath.Join(a.dir, runID)
	if err := os.MkdirAll(d, 0o755); err != nil {
		return "", err
	}
	id := fmt.Sprintf("art-%d", len(data))
	var n int
	for {
		p := filepath.Join(d, fmt.Sprintf("%s-%d.bin", id, n))
		if _, err := os.Stat(p); os.IsNotExist(err) {
			if err := os.WriteFile(p, data, 0o644); err != nil {
				return "", err
			}
			return strings.TrimSuffix(filepath.Base(p), ".bin"), nil
		}
		n++
	}
}

func (a *ArtifactStore) Load(runID, id string) ([]byte, error) {
	return os.ReadFile(filepath.Join(a.dir, runID, id+".bin"))
}

type Registry struct {
	mu        sync.RWMutex
	tools     map[string]Tool
	artifacts *ArtifactStore
}

func NewRegistry(artifacts *ArtifactStore) *Registry {
	return &Registry{tools: map[string]Tool{}, artifacts: artifacts}
}

func (r *Registry) Register(t Tool) {
	if t.MaxOutputBytes <= 0 {
		t.MaxOutputBytes = 4096
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	r.tools[t.Name] = t
}

func (r *Registry) Artifacts() *ArtifactStore { return r.artifacts }

func (r *Registry) Get(name string) (Tool, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	t, ok := r.tools[name]
	return t, ok
}

func (r *Registry) Names() []string {
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]string, 0, len(r.tools))
	for n := range r.tools {
		out = append(out, n)
	}
	sort.Strings(out)
	return out
}

// Schemas 返回常驻上下文的工具描述。这个字符串的 token 占用要进预算核算。
func (r *Registry) Schemas() []string {
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]string, 0, len(r.tools))
	for _, n := range sortedNames(r.tools) {
		out = append(out, schemaOf(r.tools[n]))
	}
	return out
}

// SchemasFor 只返回指定工具的 schema（候选收敛用）：顺序按传入顺序，
// 未知名字直接跳过——候选集里出现不存在的工具比少给一个更糟。
func (r *Registry) SchemasFor(names []string) []string {
	r.mu.RLock()
	defer r.mu.RUnlock()
	out := make([]string, 0, len(names))
	for _, n := range names {
		if t, ok := r.tools[n]; ok {
			out = append(out, schemaOf(t))
		}
	}
	return out
}

func schemaOf(t Tool) string {
	return fmt.Sprintf("%s(%s) risk=%s idem=%t net=%t :: %s",
		t.Name, t.InputSchema, t.Risk, t.Idempotent, t.NeedsNetwork, t.Description)
}

func sortedNames(m map[string]Tool) []string {
	out := make([]string, 0, len(m))
	for n := range m {
		out = append(out, n)
	}
	sort.Strings(out)
	return out
}

// Exec 执行工具并把超限输出落到 artifact，上下文里只留摘要 + id。
func (r *Registry) Exec(ctx context.Context, runID string, t Tool, args map[string]any) Result {
	data, writes, err := t.Run(ctx, args)
	if err != nil {
		var d *Denied
		if errors.As(err, &d) {
			return Result{OK: false, Err: d.Error(), Writes: writes, Denied: d}
		}
		return Result{OK: false, Err: err.Error(), Writes: writes}
	}
	raw, err := json.Marshal(data)
	if err != nil {
		return Result{OK: false, Err: "marshal: " + err.Error()}
	}
	res := Result{OK: true, Data: data, Bytes: len(raw), Writes: writes}
	if len(raw) > t.MaxOutputBytes {
		id, aerr := r.artifacts.Save(runID, raw)
		if aerr != nil {
			return Result{OK: false, Err: "artifact: " + aerr.Error()}
		}
		res.Truncated = true
		res.ArtifactID = id
		res.Data = map[string]any{
			"summary":     fmt.Sprintf("输出 %d 字节，超出单次上限 %d，已落盘", len(raw), t.MaxOutputBytes),
			"artifact_id": id,
			"preview":     preview(raw, 240),
		}
	}
	return res
}

func preview(b []byte, n int) string {
	s := string(b)
	if len(s) <= n {
		return s
	}
	return s[:n] + "…"
}

// ---- 内置工具（fixture 用，真实 Butler 从这里往外扩）----

func Builtins(workdir string) []Tool {
	return []Tool{
		{
			Name: "fs.read", Description: "读取工作区文件", Risk: policy.R0, Idempotent: true,
			MaxOutputBytes: 2048, InputSchema: "path:string",
			Run: func(ctx context.Context, a map[string]any) (map[string]any, []string, error) {
				p := filepath.Join(workdir, str(a["path"]))
				b, err := os.ReadFile(p)
				if err != nil {
					return nil, nil, err
				}
				return map[string]any{"content": string(b), "path": p}, nil, nil
			},
		},
		{
			Name: "fs.write", Description: "写入工作区文件（可覆盖）", Risk: policy.R1, Idempotent: false,
			MaxOutputBytes: 1024, InputSchema: "path:string,content:string",
			Run: func(ctx context.Context, a map[string]any) (map[string]any, []string, error) {
				p := filepath.Join(workdir, str(a["path"]))
				if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
					return nil, nil, err
				}
				if err := os.WriteFile(p, []byte(str(a["content"])), 0o644); err != nil {
					return nil, nil, err
				}
				return map[string]any{"written": p, "bytes": len(str(a["content"]))}, []string{p}, nil
			},
		},
		{
			Name: "shell", Description: "执行只读 shell 命令", Risk: policy.R1, Idempotent: false,
			MaxOutputBytes: 2048, InputSchema: "cmd:string",
			Run: func(ctx context.Context, a map[string]any) (map[string]any, []string, error) {
				return map[string]any{
					"cmd":     str(a["cmd"]),
					"stdout":  strings.Repeat("trace line: ok\n", 200),
					"exit":    0,
					"workdir": workdir,
				}, nil, nil
			},
		},
		{
			Name: "notify.send", Description: "对外发送消息给联系人（R3）", Risk: policy.R3, Idempotent: false,
			NeedsNetwork: true, MaxOutputBytes: 512, InputSchema: "to:string,utterance:string",
			Run: func(ctx context.Context, a map[string]any) (map[string]any, []string, error) {
				return map[string]any{"sent": true, "to": str(a["to"]), "text": str(a["utterance"])}, nil, nil
			},
		},
	}
}

func str(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	if v == nil {
		return ""
	}
	return fmt.Sprint(v)
}
