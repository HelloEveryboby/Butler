#!/usr/bin/env bash
# 启动 Butler 翻译后端（扩展的 WebSocket 服务端）。
# 用法： frontend/translate/scripts/start-server.sh [端口]
set -euo pipefail
PORT="${1:-8765}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT"
exec python3 -m package.document.translate_system.cli serve --host 127.0.0.1 --port "$PORT"
