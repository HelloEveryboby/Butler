// Package budget 实现 Butler 的双预算：token 与上行字节。
// 端侧（穿戴节点）比 token 更先撞墙的是回传带宽，所以两个维度都要在模型调用前校。
package budget

import (
	"fmt"
	"time"
)

type Budget struct {
	Tokens      int   `json:"tokens"`
	Steps       int   `json:"steps"`
	WallclockMS int64 `json:"wallclock_ms"`
	UplinkBytes int   `json:"uplink_bytes"`
}

func Default() Budget {
	return Budget{Tokens: 24000, Steps: 40, WallclockMS: 600000, UplinkBytes: 1 << 20}
}

type Usage struct {
	Tokens      int
	Steps       int
	UplinkBytes int
	Started     time.Time
}

func (b Budget) NewUsage() *Usage { return &Usage{Started: time.Now()} }

func (u *Usage) AddStep()               { u.Steps++ }
func (u *Usage) AddTokens(n int)        { u.Tokens += n }
func (u *Usage) AddUplink(bytes int)    { u.UplinkBytes += bytes }
func (u *Usage) Elapsed() time.Duration { return time.Since(u.Started) }

// Exceeded 在每步开始前调用，返回第一个越界的维度。
func (u *Usage) Exceeded(b Budget) error {
	if b.Steps > 0 && u.Steps >= b.Steps {
		return fmt.Errorf("budget: steps %d/%d", u.Steps, b.Steps)
	}
	if b.Tokens > 0 && u.Tokens >= b.Tokens {
		return fmt.Errorf("budget: tokens %d/%d", u.Tokens, b.Tokens)
	}
	if b.UplinkBytes > 0 && u.UplinkBytes >= b.UplinkBytes {
		return fmt.Errorf("budget: uplink %d/%d", u.UplinkBytes, b.UplinkBytes)
	}
	if b.WallclockMS > 0 && u.Elapsed().Milliseconds() >= b.WallclockMS {
		return fmt.Errorf("budget: wallclock %dms/%dms", u.Elapsed().Milliseconds(), b.WallclockMS)
	}
	return nil
}
