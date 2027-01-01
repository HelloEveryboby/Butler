// Package engine 是下载引擎：HTTP Range 分片、断点续传、全局限速。
//
// 只做协议与字节，不认识数据库、不认识协议层——上层拿 Progress 回调自己落库。
// 断点续传用一份 JSON 控制文件（对齐 aria2 的 .aria2 控制文件职责，格式自定）：
// 记录总长、ETag 与每段已完成字节。
//
// 一个必须写对的点（实测踩过）：每段的进度要**实时**落控制文件。
// 只在"整段结束"时记一次的话，暂停在 20% 会从段起点重下——结果正确、行为是错的。
package engine

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Options 是一次下载的参数。
type Options struct {
	URI         string
	SaveDir     string
	Filename    string
	Connections int
	MaxRate     int64 // 字节/秒，0 表示不限速
	Headers     map[string]string
	Client      *http.Client
}

// Result 是成功下载的结果。
type Result struct {
	Path      string
	Total     int64
	Elapsed   time.Duration
	Parallel  int
	Resumed   int64 // 本次从控制文件恢复的字节数
	RangeUsed bool
}

// Control 是控制文件结构。
type Control struct {
	URI      string     `json:"uri"`
	Total    int64      `json:"total"`
	ETag     string     `json:"etag,omitempty"`
	Segments []SegState `json:"segments"`
}

// SegState 是一段的状态：左闭右闭区间 + 已完成字节。
type SegState struct {
	Start int64 `json:"start"`
	End   int64 `json:"end"`
	Done  int64 `json:"done"`
}

// segment 是运行期的一段，done 用原子量让"读进度"和"写数据"可以并发。
type segment struct {
	start int64
	end   int64
	done  atomic.Int64
}

func (s *segment) size() int64 { return s.end - s.start + 1 }

// limiter 是全局令牌桶：多段共享一个速率，而不是每段各限一份。
type limiter struct {
	rate   int64
	mu     sync.Mutex
	tokens float64
	last   time.Time
}

func newLimiter(rate int64) *limiter {
	if rate <= 0 {
		return nil
	}
	return &limiter{rate: rate, tokens: float64(rate) / 4, last: time.Now()}
}

func (l *limiter) wait(n int) {
	if l == nil {
		return
	}
	l.mu.Lock()
	l.tokens += float64(time.Since(l.last).Seconds()) * float64(l.rate)
	l.last = time.Now()
	if max := float64(l.rate) / 2; l.tokens > max {
		l.tokens = max
	}
	l.tokens -= float64(n)
	var sleep time.Duration
	if l.tokens < 0 {
		sleep = time.Duration(-l.tokens / float64(l.rate) * float64(time.Second))
		if sleep > 200*time.Millisecond {
			sleep = 200 * time.Millisecond
		}
	}
	l.mu.Unlock()
	if sleep > 0 {
		time.Sleep(sleep)
	}
}

var unsafeName = regexp.MustCompile(`[\\/:*?"<>|\x00-\x1f]`)

// GuessFilename 从 Content-Disposition 或 URL 推出文件名，并清洗危险字符。
func GuessFilename(resp *http.Response, rawURL string) string {
	if resp != nil {
		if cd := resp.Header.Get("Content-Disposition"); cd != "" {
			if m := regexp.MustCompile(`filename\*=UTF-8''([^;]+)`).FindStringSubmatch(cd); m != nil {
				if s, err := url.QueryUnescape(m[1]); err == nil && s != "" {
					return Sanitize(s)
				}
			}
			if m := regexp.MustCompile(`filename="?([^";]+)"?`).FindStringSubmatch(cd); m != nil && m[1] != "" {
				return Sanitize(m[1])
			}
		}
	}
	if u, err := url.Parse(rawURL); err == nil {
		base := path.Base(u.Path)
		if base != "" && base != "/" && base != "." {
			return Sanitize(base)
		}
	}
	return "download.bin"
}

// Sanitize 去掉路径分隔符与控制字符，杜绝 ../ 与绝对路径写入。
func Sanitize(name string) string {
	name = strings.TrimSpace(name)
	name = unsafeName.ReplaceAllString(name, "_")
	name = strings.Trim(name, ". ")
	if name == "" || name == "_" {
		return "download.bin"
	}
	if len(name) > 200 {
		name = name[:200]
	}
	return name
}

func (o *Options) httpClient() *http.Client {
	if o.Client != nil {
		return o.Client
	}
	return &http.Client{
		Timeout: 0,
		Transport: &http.Transport{
			MaxIdleConnsPerHost:   o.Connections + 2,
			MaxConnsPerHost:       o.Connections + 2,
			ResponseHeaderTimeout: 30 * time.Second,
		},
	}
}

func (o *Options) setHeaders(req *http.Request) {
	req.Header.Set("User-Agent", "motrix-rea/0.1 (+go)")
	for k, v := range o.Headers {
		req.Header.Set(k, v) // 头注入由 safety 层在入口拦，这里照实发
	}
}

// Download 执行下载；ctx 取消即视为暂停，控制文件保留真实进度。
func Download(ctx context.Context, opt Options, ctlPath string, onProgress func(done, total int64)) (Result, error) {
	if opt.Connections <= 0 {
		opt.Connections = 8
	}
	cli := opt.httpClient()
	head, err := http.NewRequestWithContext(ctx, http.MethodHead, opt.URI, nil)
	if err != nil {
		return Result{}, err
	}
	opt.setHeaders(head)
	resp, err := cli.Do(head)
	if err != nil {
		return Result{}, fmt.Errorf("HEAD: %w", err)
	}
	resp.Body.Close()

	total := resp.ContentLength
	acceptRanges := strings.Contains(strings.ToLower(resp.Header.Get("Accept-Ranges")), "bytes")
	etag := resp.Header.Get("ETag")

	name := opt.Filename
	if name == "" {
		name = GuessFilename(resp, opt.URI)
	}
	name = Sanitize(name)
	outPath := filepath.Join(opt.SaveDir, name)
	if err := os.MkdirAll(opt.SaveDir, 0o755); err != nil {
		return Result{}, err
	}

	// 读控制文件：URI/长度/ETag 任一不符就丢掉重来（源变了，续传是错的）。
	var prev Control
	resumed := int64(0)
	if b, err := os.ReadFile(ctlPath); err == nil {
		if json.Unmarshal(b, &prev) == nil && prev.URI == opt.URI &&
			(total <= 0 || prev.Total == total) && (etag == "" || prev.ETag == etag) {
			for _, s := range prev.Segments {
				resumed += s.Done
			}
		} else {
			prev = Control{}
			resumed = 0
		}
	}

	f, err := os.OpenFile(outPath, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return Result{}, err
	}
	defer f.Close()

	start := time.Now()
	var done atomic.Int64
	done.Store(resumed)
	lim := newLimiter(opt.MaxRate)

	// ---- 不支持 Range / 长度未知：单连接顺序拉 ----
	if !acceptRanges || total <= 0 {
		if err := f.Truncate(0); err != nil {
			return Result{}, err
		}
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, opt.URI, nil)
		opt.setHeaders(req)
		rs, err := cli.Do(req)
		if err != nil {
			return Result{}, err
		}
		defer rs.Body.Close()
		buf := make([]byte, 32<<10)
		var off int64
		for {
			n, rerr := rs.Body.Read(buf)
			if n > 0 {
				lim.wait(n)
				if _, werr := f.WriteAt(buf[:n], off); werr != nil {
					return Result{}, werr
				}
				off += int64(n)
				if onProgress != nil {
					onProgress(off, total)
				}
			}
			if rerr != nil {
				if errors.Is(rerr, io.EOF) {
					break
				}
				return Result{}, rerr
			}
		}
		if err := f.Truncate(off); err != nil {
			return Result{}, err
		}
		_ = os.Remove(ctlPath)
		if onProgress != nil {
			onProgress(off, off)
		}
		return Result{Path: outPath, Total: off, Elapsed: time.Since(start), Parallel: 1}, nil
	}

	// ---- 分片：沿用控制文件里的分段，没有就按连接数切 ----
	var segs []*segment
	if len(prev.Segments) > 0 {
		for _, s := range prev.Segments {
			sg := &segment{start: s.Start, end: s.End}
			clamp := s.Done
			if clamp < 0 {
				clamp = 0
			}
			if clamp > sg.size() {
				clamp = sg.size()
			}
			sg.done.Store(clamp)
			segs = append(segs, sg)
		}
	} else {
		n := opt.Connections
		chunk := total / int64(n)
		if chunk <= 0 {
			n, chunk = 1, total
		}
		for i := 0; i < n; i++ {
			s := int64(i) * chunk
			e := s + chunk - 1
			if i == n-1 {
				e = total - 1
			}
			segs = append(segs, &segment{start: s, end: e})
		}
	}
	if err := f.Truncate(total); err != nil {
		return Result{}, err
	}

	saveCtl := func() {
		segsState := make([]SegState, 0, len(segs))
		for _, sg := range segs {
			segsState = append(segsState, SegState{Start: sg.start, End: sg.end, Done: sg.done.Load()})
		}
		ctl := Control{URI: opt.URI, Total: total, ETag: etag, Segments: segsState}
		if b, err := json.Marshal(ctl); err == nil {
			tmp := ctlPath + ".tmp"
			if os.WriteFile(tmp, b, 0o644) == nil {
				_ = os.Rename(tmp, ctlPath) // 原子替换，避免半截控制文件
			}
		}
	}

	stop := make(chan struct{})
	var wgTick sync.WaitGroup
	wgTick.Add(1)
	go func() {
		defer wgTick.Done()
		t := time.NewTicker(300 * time.Millisecond)
		defer t.Stop()
		for {
			select {
			case <-stop:
				return
			case <-t.C:
				saveCtl() // 关键：段内进度实时落盘
				if onProgress != nil {
					onProgress(done.Load(), total)
				}
			}
		}
	}()
	saveCtl()
	if onProgress != nil {
		onProgress(done.Load(), total)
	}

	var wg sync.WaitGroup
	errCh := make(chan error, len(segs))
	for _, sg := range segs {
		if sg.done.Load() >= sg.size() {
			continue // 这段之前已下完
		}
		wg.Add(1)
		go func(sg *segment) {
			defer wg.Done()
			from := sg.start + sg.done.Load()
			req, _ := http.NewRequestWithContext(ctx, http.MethodGet, opt.URI, nil)
			opt.setHeaders(req)
			req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", from, sg.end))
			rs, err := cli.Do(req)
			if err != nil {
				if ctx.Err() == nil {
					errCh <- err
				}
				return
			}
			defer rs.Body.Close()
			if rs.StatusCode != http.StatusPartialContent && !(rs.StatusCode == http.StatusOK && from == 0) {
				errCh <- fmt.Errorf("range %d-%d: http %d", from, sg.end, rs.StatusCode)
				return
			}
			buf := make([]byte, 32<<10)
			off := from
			for off <= sg.end {
				want := int64(len(buf))
				if rem := sg.end - off + 1; rem < want {
					want = rem
				}
				n, rerr := rs.Body.Read(buf[:want])
				if n > 0 {
					lim.wait(n)
					if _, werr := f.WriteAt(buf[:n], off); werr != nil {
						errCh <- werr
						return
					}
					off += int64(n)
					sg.done.Add(int64(n))
					done.Add(int64(n))
				}
				if rerr != nil {
					if ctx.Err() != nil {
						return // 暂停：进度已由 ticker 落盘，这里不再写
					}
					if errors.Is(rerr, io.EOF) {
						if off <= sg.end {
							errCh <- fmt.Errorf("short body: got %d/%d", off-sg.start, sg.size())
						}
						return
					}
					errCh <- rerr
					return
				}
			}
		}(sg)
	}
	wg.Wait()
	close(stop)
	wgTick.Wait()
	saveCtl()
	// 所有下载 goroutine 已退出，这里才能关 errCh；
	// 不关就 `for e := range errCh` 会永久阻塞——表现为"字节数满了、状态还停在 downloading"。
	close(errCh)

	if onProgress != nil {
		onProgress(done.Load(), total)
	}
	if ctx.Err() != nil {
		return Result{Path: outPath, Total: total, Elapsed: time.Since(start),
			Parallel: len(segs), Resumed: resumed, RangeUsed: true}, context.Canceled
	}
	for e := range errCh {
		if e != nil {
			return Result{}, e
		}
	}
	if d := done.Load(); d < total {
		return Result{}, fmt.Errorf("incomplete: %d/%d bytes", d, total)
	}
	if err := os.Remove(ctlPath); err != nil && !os.IsNotExist(err) {
		return Result{}, err
	}
	return Result{Path: outPath, Total: total, Elapsed: time.Since(start),
		Parallel: len(segs), Resumed: resumed, RangeUsed: true}, nil
}

// ParseConnections 解析 -x 参数（1..16），越界夹紧——16 之后不再线性增长，见实测。
func ParseConnections(s string) int {
	n, err := strconv.Atoi(s)
	if err != nil || n <= 0 {
		return 8
	}
	if n > 16 {
		return 16
	}
	return n
}
