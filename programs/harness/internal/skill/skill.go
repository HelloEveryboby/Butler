// Package skill 实现技能渐进披露：frontmatter 常驻，正文按需加载，
// 多个已加载技能共享一个 token 预算，超了就最老的先掉。
package skill

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"butler.dev/harness/internal/compact"
)

type Skill struct {
	Name        string   `json:"name"`
	Description string   `json:"description"`
	WhenToUse   string   `json:"when_to_use"`
	Tags        []string `json:"tags"`
	Body        string   `json:"-"`
	Path        string   `json:"path"`
}

// Describe 是常驻上下文的那一行——只放"叫什么、什么时候用"，不放正文。
func (s Skill) Describe() string {
	when := s.WhenToUse
	if when == "" {
		when = s.Description
	}
	return fmt.Sprintf("%s :: %s", s.Name, when)
}

type Catalog struct {
	skills map[string]Skill
	order  []string
}

// Load 遍历 <dir>/<name>/SKILL.md。缺 frontmatter 的技能直接跳过——宁可不可见，
// 也不要让一个没有"何时使用"的技能常驻吃掉注意力预算。
func Load(dir string) (*Catalog, error) {
	c := &Catalog{skills: map[string]Skill{}}
	entries, err := os.ReadDir(dir)
	if err != nil {
		if os.IsNotExist(err) {
			return c, nil
		}
		return nil, err
	}
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		p := filepath.Join(dir, e.Name(), "SKILL.md")
		raw, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		s, err := Parse(raw, p)
		if err != nil || s.Name == "" {
			continue
		}
		c.skills[s.Name] = s
		c.order = append(c.order, s.Name)
	}
	sort.Strings(c.order)
	return c, nil
}

func Parse(raw []byte, path string) (Skill, error) {
	text := strings.ReplaceAll(string(raw), "\r\n", "\n")
	if !strings.HasPrefix(text, "---\n") {
		return Skill{}, fmt.Errorf("skill %s: 缺少 frontmatter", path)
	}
	rest := text[4:]
	end := strings.Index(rest, "\n---")
	if end < 0 {
		return Skill{}, fmt.Errorf("skill %s: frontmatter 未闭合", path)
	}
	meta := rest[:end]
	body := strings.TrimPrefix(rest[end+4:], "\n")

	s := Skill{Path: path, Body: body}
	for _, line := range strings.Split(meta, "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		k, v, ok := strings.Cut(line, ":")
		if !ok {
			continue
		}
		k = strings.TrimSpace(k)
		v = strings.TrimSpace(v)
		switch k {
		case "name":
			s.Name = v
		case "description":
			s.Description = v
		case "when_to_use":
			s.WhenToUse = v
		case "tags":
			for _, t := range strings.Split(strings.Trim(v, "[]"), ",") {
				if t = strings.TrimSpace(t); t != "" {
					s.Tags = append(s.Tags, t)
				}
			}
		}
	}
	return s, nil
}

func (c *Catalog) Names() []string { return append([]string{}, c.order...) }

func (c *Catalog) Get(name string) (Skill, bool) {
	s, ok := c.skills[name]
	return s, ok
}

// Describe 返回常驻目录，调用方用它的 token 数核对"常驻成本"。
func (c *Catalog) Describe() []string {
	out := make([]string, 0, len(c.order))
	for _, n := range c.order {
		out = append(out, c.skills[n].Describe())
	}
	return out
}

// Session 管理一次 run 内已加载的技能正文与共享预算。
type Session struct {
	catalog *Catalog
	budget  int
	loaded  []string
	dropped []string
}

func NewSession(c *Catalog, budget int) *Session {
	if budget <= 0 {
		budget = 1200
	}
	return &Session{catalog: c, budget: budget}
}

func (s *Session) Catalog() *Catalog { return s.catalog }

// Load 载入正文；超出共享预算时，最老的先掉。重复加载不重复占预算。
func (s *Session) Load(name string) (Skill, bool, error) {
	sk, ok := s.catalog.Get(name)
	if !ok {
		return Skill{}, false, fmt.Errorf("未知技能: %s（可用：%s）", name, strings.Join(s.catalog.Names(), "、"))
	}
	for _, n := range s.loaded {
		if n == name {
			return sk, true, nil // 已加载
		}
	}
	s.loaded = append(s.loaded, name)
	s.trim()
	return sk, true, nil
}

func (s *Session) trim() {
	for s.usedTokens() > s.budget && len(s.loaded) > 1 {
		oldest := s.loaded[0]
		s.loaded = s.loaded[1:]
		s.dropped = append(s.dropped, oldest)
	}
}

func (s *Session) usedTokens() int {
	sum := 0
	for _, n := range s.loaded {
		sk, ok := s.catalog.Get(n)
		if !ok {
			continue
		}
		sum += compact.EstTokens(sk.Body)
	}
	return sum
}

func (s *Session) LoadedNames() []string { return append([]string{}, s.loaded...) }
func (s *Session) Dropped() []string     { return append([]string{}, s.dropped...) }

func (s *Session) Body(name string) string {
	sk, ok := s.catalog.Get(name)
	if !ok {
		return ""
	}
	return sk.Body
}

func (s *Session) UsedTokens() int { return s.usedTokens() }
