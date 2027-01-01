// Package memory 实现分层记忆文件：从宽到窄拼接、不互相覆盖，并能在压缩后重读。
// 记忆不是提示词的一部分，是"harness 会重新加载的文件"，所以用户手改即刻生效。
package memory

import (
	"os"
	"path/filepath"
	"strings"
)

type Layer struct {
	Scope string
	Path  string
	Text  string
}

type Layers struct {
	Items []Layer
}

// Load 读取 user / project / session 三层。缺失的层直接略过，不报错。
func Load(dir, sessionKey string) (Layers, error) {
	var out Layers
	files := []struct {
		scope string
		name  string
	}{
		{"user", "user.md"},
		{"project", "project.md"},
		{"session", "session-" + sanitize(sessionKey) + ".md"},
	}
	for _, f := range files {
		p := filepath.Join(dir, f.name)
		raw, err := os.ReadFile(p)
		if err != nil {
			if os.IsNotExist(err) {
				continue
			}
			return out, err
		}
		t := strings.TrimSpace(string(raw))
		if t == "" {
			continue
		}
		out.Items = append(out.Items, Layer{Scope: f.scope, Path: p, Text: t})
	}
	return out, nil
}

// Text 按"从宽到窄"拼接：用户偏好 → 项目约定 → 本次会话事实。
// 顺序不能反，否则越具体的规则越容易被通用规则盖掉。
func (l Layers) Text() string {
	var b strings.Builder
	for _, it := range l.Items {
		b.WriteString("【" + it.Scope + "】\n")
		b.WriteString(it.Text)
		b.WriteString("\n")
	}
	return strings.TrimSpace(b.String())
}

func (l Layers) Sources() []string {
	out := make([]string, 0, len(l.Items))
	for _, it := range l.Items {
		out = append(out, it.Path)
	}
	return out
}

func sanitize(s string) string {
	if s == "" {
		return "default"
	}
	return strings.NewReplacer(":", "_", "/", "_", "\\", "_").Replace(s)
}
