// Package safety 负责入口校验：目录白名单、文件名、请求头。
//
// 这一层存在的理由很具体——Motrix 2.6.1 / 2.7.1 两次安全更新修的就是三件事：
// 限制已配对工具能写的目录、下载前校验文件名与保存路径、加强请求头与文件名校验。
// MDXP 一开，这个进程就是"能被远程命令写文件"的服务，所以校验必须在入口做，
// 不能指望调用方自觉。
package safety

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// ErrOutside 表示目标路径落在白名单目录之外。
var ErrOutside = errors.New("path outside allowed roots")

// Policy 是一组允许写入的根目录。
type Policy struct {
	Roots []string
}

// New 规范化根目录（相对路径转绝对、解析符号链接），并去重。
func New(roots []string) (Policy, error) {
	var out []string
	for _, r := range roots {
		if strings.TrimSpace(r) == "" {
			continue
		}
		abs, err := filepath.Abs(r)
		if err != nil {
			return Policy{}, err
		}
		if resolved, err := resolveExisting(abs); err == nil {
			abs = resolved
		}
		out = append(out, abs)
	}
	if len(out) == 0 {
		return Policy{}, errors.New("no allowed roots configured")
	}
	return Policy{Roots: out}, nil
}

// resolveExisting 解析已存在部分的符号链接，不存在则解析父目录。
func resolveExisting(p string) (string, error) {
	cur := p
	for {
		if _, err := os.Lstat(cur); err == nil {
			return filepath.EvalSymlinks(cur)
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			return p, nil
		}
		cur = parent
	}
}

// CheckDir 校验保存目录落在白名单内，返回规范化后的绝对路径。
// 用 Clean + 前缀比较，且比较时补分隔符，避免 /data/dl-evil 命中 /data/dl。
func (p Policy) CheckDir(dir string) (string, error) {
	if strings.TrimSpace(dir) == "" {
		return "", errors.New("empty save dir")
	}
	abs, err := filepath.Abs(dir)
	if err != nil {
		return "", err
	}
	abs = filepath.Clean(abs)
	if resolved, err := resolveExisting(abs); err == nil {
		abs = resolved
	}
	for _, root := range p.Roots {
		if abs == root || strings.HasPrefix(abs, root+string(os.PathSeparator)) {
			return abs, nil
		}
	}
	return "", fmt.Errorf("%w: %s (allowed: %v)", ErrOutside, abs, p.Roots)
}

// CheckName 校验文件名：不能带路径分隔符、控制字符、不能是 . 或 ..。
func (p Policy) CheckName(name string) error {
	if name == "" {
		return errors.New("empty filename")
	}
	if strings.ContainsAny(name, `/\`) {
		return fmt.Errorf("filename contains path separator: %q", name)
	}
	if name == "." || name == ".." {
		return fmt.Errorf("illegal filename %q", name)
	}
	for _, r := range name {
		if r < 0x20 || r == 0x7f {
			return fmt.Errorf("filename contains control char: %q", name)
		}
	}
	if len(name) > 200 {
		return fmt.Errorf("filename too long: %d bytes", len(name))
	}
	return nil
}

// forbiddenHeaders 是调用方不得覆写的头，避免把协议/长度语义改坏。
var forbiddenHeaders = map[string]bool{
	"host":            true,
	"content-length":  true,
	"range":           true,
	"connection":      true,
	"transfer-encoding": true,
}

// CheckHeaders 校验外部传入的请求头：禁 CRLF 注入、禁覆写关键头、限数量与长度。
func (p Policy) CheckHeaders(h map[string]string) error {
	if len(h) > 32 {
		return fmt.Errorf("too many headers: %d", len(h))
	}
	for k, v := range h {
		if strings.ContainsAny(k, ":\r\n") || strings.ContainsAny(v, "\r\n") {
			return fmt.Errorf("header injection attempt: %q", k)
		}
		if forbiddenHeaders[strings.ToLower(k)] {
			return fmt.Errorf("header %q is reserved", k)
		}
		if len(k) > 64 || len(v) > 4096 {
			return errors.New("header too large")
		}
	}
	return nil
}
