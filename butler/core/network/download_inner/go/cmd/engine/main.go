// Command engine 是下载引擎的常驻进程：
// 只做下载、落库、状态机，把 HTTP 控制面绑在回环地址上，协议由 TypeScript 层负责。
//
// 为什么引擎独立成进程：引擎要的是"冷启动几毫秒、常驻几 MB、单文件分发"，协议层要的是
// "直接消费官方 Zod schema"。两件事的最优语言不同，分层比二选一划算；官方 Motrix 自己
// 也是这么切的（"换 Rust 只换最底下那层"）。
package main

import (
	"flag"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"motrix-engine/internal/api"
	"motrix-engine/internal/manager"
	"motrix-engine/internal/safety"
	"motrix-engine/internal/store"
)

func main() {
	addr := flag.String("addr", "127.0.0.1:18178", "控制面监听地址（建议只绑回环）")
	dataDir := flag.String("data", defaultDataDir(), "数据目录（tasks.db 与断点续传控制文件）")
	roots := flag.String("root", defaultDownloads(), "允许写入的目录白名单，逗号分隔")
	token := flag.String("token", "", "共享令牌；非空时要求 Authorization: Bearer <token>")
	concurrency := flag.Int("concurrency", 4, "同时下载的任务数上限")
	flag.Parse()

	if err := os.MkdirAll(*dataDir, 0o755); err != nil {
		log.Fatalf("建数据目录失败: %v", err)
	}
	list := []string{}
	for _, r := range strings.Split(*roots, ",") {
		if strings.TrimSpace(r) == "" {
			continue
		}
		if err := os.MkdirAll(r, 0o755); err != nil {
			log.Fatalf("建白名单目录失败 %s: %v", r, err)
		}
		list = append(list, r)
	}
	policy, err := safety.New(list)
	if err != nil {
		log.Fatalf("白名单无效: %v", err)
	}

	st, err := store.Open(filepath.Join(*dataDir, "tasks.db"))
	if err != nil {
		log.Fatalf("打开数据库失败: %v", err)
	}
	defer st.Close()

	m := manager.New(st, policy, filepath.Join(*dataDir, "ctl"), *concurrency)
	if n := m.Recover(); n > 0 {
		log.Printf("恢复未完成任务 %d 个", n)
	}

	srv := &http.Server{
		Handler:           api.New(m, st, *token).Handler(),
		ReadHeaderTimeout: 5 * time.Second,
	}
	ln, err := net.Listen("tcp", *addr)
	if err != nil {
		log.Fatalf("监听 %s 失败: %v", *addr, err)
	}
	log.Printf("engine listening on http://%s (data=%s)", *addr, *dataDir)
	if err := srv.Serve(ln); err != nil {
		log.Fatalf("服务退出: %v", err)
	}
}

func defaultDataDir() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return ".motrix-engine"
	}
	return filepath.Join(home, ".motrix-engine")
}

func defaultDownloads() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return "."
	}
	return filepath.Join(home, "Downloads")
}
