.PHONY: test race fmt vet validate demo demo-p1 demo-p2 demo-all demo-sandbox demo-eval demo-tools demo-map clean check arm64

test:
	go test ./...

race:
	go test -race ./...

fmt:
	gofmt -w .

vet:
	go vet ./...

check: fmt vet test race

# P0 端到端：跑一次真实 run（读目录 → 结论），再用 Python 基准校验轨迹
demo:
	rm -rf /tmp/hstate
	go run ./cmd/harnessctl run --root /tmp/hstate --prompt "看看目录"
	python3 tools/validate_events.py /tmp/hstate/sessions/*/*.jsonl

# P1 端到端之一：计划模式（只研究 → 写计划 → 批准 → 才执行）+ 钩子 + 分层记忆
demo-p1:
	rm -rf /tmp/hstate-p1
	mkdir -p /tmp/hstate-p1/memory /tmp/hstate-p1/skills/recon
	printf '称呼我为老板；回答用中文，结论先行。\n' > /tmp/hstate-p1/memory/user.md
	printf 'Butler 项目：内核用 Go，TUI 用 TypeScript。\n' > /tmp/hstate-p1/memory/project.md
	printf -- '---\nname: recon\ndescription: 目录侦察\nwhen_to_use: 需要了解工作目录结构时\ntags: [demo]\n---\n1. 先 ls 看顶层\n2. 再看子目录大小\n3. 汇报文件数与可疑项\n' > /tmp/hstate-p1/skills/recon/SKILL.md
	go run ./cmd/harnessctl run --root /tmp/hstate-p1 --run p1-plan --script p1 \
		--plan-mode --hooks --yes --skills /tmp/hstate-p1/skills --memory /tmp/hstate-p1/memory \
		--prompt "整理一下工作目录"
	go run ./cmd/harnessctl replay --root /tmp/hstate-p1 --run p1-plan
	python3 tools/validate_events.py /tmp/hstate-p1/sessions/*/*.jsonl

# P1 端到端之二：技能渐进披露 + 子 agent 只回 summary（子 run 落在 tui_main_child/）
demo-p2:
	rm -rf /tmp/hstate-p2
	mkdir -p /tmp/hstate-p2/skills/recon
	printf -- '---\nname: recon\ndescription: 目录侦察\nwhen_to_use: 需要了解工作目录结构时\ntags: [demo]\n---\n1. 先 ls 看顶层\n2. 汇报文件数\n' > /tmp/hstate-p2/skills/recon/SKILL.md
	go run ./cmd/harnessctl run --root /tmp/hstate-p2 --run p2-sub --script p2 \
		--skills /tmp/hstate-p2/skills --prompt "侦察一下工作目录"
	go run ./cmd/harnessctl replay --root /tmp/hstate-p2 --run p2-sub
	python3 tools/validate_events.py /tmp/hstate-p2/sessions/*/*.jsonl

# P2 端到端之一：沙箱。
# 有 bwrap 就真起容器；没有则**拒绝执行**（退出码 3）——不可用即拒绝，不偷偷裸跑。
# 想在有 bwrap 的机器上看到"拒绝"分支，用 BUTLER_NO_SANDBOX=1 强制关掉。
demo-sandbox:
	@echo "== 探测（有 bwrap 就真执行，没有就拒绝，退出码 3）=="; go run ./cmd/harnessctl sandbox --cmd "ls" || echo "  ↳ 拒绝执行（预期行为：本机缺 bwrap）"
	@echo "== 危险命令被规则筛掉（先于沙箱）=="; go run ./cmd/harnessctl sandbox --cmd "rm -rf /" || echo "  ↳ 拒绝执行（预期行为）"
	@echo "== 密钥遮盖：工作区里放一个 .env，沙箱里读不到 =="; \
		WSDIR=$$(mktemp -d) && printf 'SECRET=1\n' > $$WSDIR/.env && mkdir -p $$WSDIR/.git && touch $$WSDIR/note.txt && \
		go run ./cmd/harnessctl sandbox --ws $$WSDIR --cmd "cat .env 2>&1 || true; cat note.txt"; rm -rf $$WSDIR
	@echo "== 只读根：写 /etc 必然失败 =="; go run ./cmd/harnessctl sandbox --cmd "touch /etc/probe 2>&1 || true"
	@echo "== 断网：解析不由本机负责 =="; go run ./cmd/harnessctl sandbox --cmd "getent hosts mirrors.aliyun.com || echo 断网"

# P2 端到端之二：行为骨架基准。先生成，再比对；改坏基准必须报错。
demo-eval: demo-p1
	go run ./cmd/harnessctl eval --root /tmp/hstate-p1 --run p1-plan --write
	go run ./cmd/harnessctl eval --root /tmp/hstate-p1 --run p1-plan

# P2.5 之一：筛选。看候选收敛把哪几个工具挑出来，以及省了多少 schema token。
demo-tools:
	@echo "== 给日志工具 =="; go run ./cmd/harnessctl tools --cmd "把日志最后几行发我"
	@echo "== 给账单工具 =="; go run ./cmd/harnessctl tools --cmd "这个月花了多少钱"
	@echo "== 纯中文口语（没写标识符）只能尽力而为 =="; go run ./cmd/harnessctl tools --cmd "帮我看下那玩意儿"

# P2.5 之二：排序。同一仓库不同 query 渲染出不同的"该从哪看起"。
demo-map:
	@echo "== 问沙箱 =="; go run ./cmd/harnessctl map --dir . --budget 80 --prompt "沙箱 拒绝 bwrap"
	@echo "== 问计划模式 =="; go run ./cmd/harnessctl map --dir . --budget 80 --prompt "计划模式 plan PlanMode"

demo-all: demo demo-p1 demo-p2 demo-sandbox demo-eval demo-tools demo-map

validate:
	python3 tools/validate_events.py $(shell ls harness-state/sessions/*/*.jsonl 2>/dev/null)

# 端侧产物：零依赖静态单文件（穿戴主机 arm64 / 家用主机 amd64 都用得上）
arm64:
	CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -ldflags="-s -w" -o /tmp/harnessctl-arm64 ./cmd/harnessctl

clean:
	rm -rf /tmp/hstate /tmp/hstate-p1 /tmp/hstate-p2 harness-state
