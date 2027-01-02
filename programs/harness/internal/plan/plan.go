// Package plan 把计划落成文件。
// 理由：对话会被压缩或清空，文件不会；压缩后必须从磁盘重读。
package plan

import (
	"os"
	"path/filepath"
)

type Store struct{ dir string }

func NewStore(dir string) *Store { return &Store{dir: dir} }

func (s *Store) path(runID string) string {
	return filepath.Join(s.dir, runID+".md")
}

func (s *Store) Write(runID, content string) error {
	if err := os.MkdirAll(s.dir, 0o755); err != nil {
		return err
	}
	tmp := s.path(runID) + ".tmp"
	if err := os.WriteFile(tmp, []byte(content), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, s.path(runID))
}

func (s *Store) Read(runID string) (string, error) {
	raw, err := os.ReadFile(s.path(runID))
	if err != nil {
		if os.IsNotExist(err) {
			return "", nil
		}
		return "", err
	}
	return string(raw), nil
}
