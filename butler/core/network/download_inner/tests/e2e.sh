#!/usr/bin/env bash
# 端到端验收：真 Go 引擎 + 真 TS 协议层 + 真文件 + 真断点续传。
#
# 断言四件事：
#   1. 40 MiB 走 8 连接下完，MD5 与源一致；
#   2. 暂停后控制文件记录的字节数与库里一致（真进度，不是段起点）；
#   3. 续传后 MD5 仍一致（存量字节没被清零）；
#   4. 完成后控制文件清理、状态 completed、finalPath 落库。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${WORK:-/tmp/motrix-e2e}"
GO_BIN="${GO_BIN:-/usr/local/go/bin/go}"
ENGINE_PORT="${ENGINE_PORT:-18198}"
MDXP_PORT="${MDXP_PORT:-18199}"
RATE="${RATE:-262144}"
SIZE="${SIZE:-41943040}"

pass=0
fail=0
ok() { echo "  ✓ $1"; pass=$((pass + 1)); }
bad() { echo "  ✗ $1"; fail=$((fail + 1)); }

cleanup() {
  [[ -n "${MDXP_PID:-}" ]] && kill "$MDXP_PID" 2>/dev/null || true
  [[ -n "${SLOW_PID:-}" ]] && kill "$SLOW_PID" 2>/dev/null || true
  pkill -x engine 2>/dev/null || true
}
trap cleanup EXIT

echo "== 0. 编译引擎 =="
mkdir -p "$WORK/data" "$WORK/dl"
rm -rf "$WORK/data"/* "$WORK/dl"/*
(cd "$ROOT/go" && GOPATH="${GOPATH:-/tmp/mxprobe/gopath}" GOCACHE="${GOCACHE:-/tmp/mxprobe/gocache}" GOFLAGS=-mod=mod "$GO_BIN" build -o "$WORK/engine" ./cmd/engine)
echo "  engine: $(stat -c%s "$WORK/engine") bytes"

[[ -f "$WORK/src.bin" && "$(stat -c%s "$WORK/src.bin")" == "$SIZE" ]] || head -c "$SIZE" /dev/urandom > "$WORK/src.bin"
SRC_MD5=$(md5sum "$WORK/src.bin" | cut -d' ' -f1)

echo "== 1. 起限速源 + 引擎 + 协议层 =="
pkill -x engine 2>/dev/null || true   # 上一轮残留会占住引擎端口
sleep 0.3
SRC_PORT=8765   # tests/slowserve.py 端口写死，改这里不如改那个脚本，别两处各说各话
python3 - <<'PYCHK' || { echo "端口 8765 已被占用，先停掉旧的限速源"; exit 1; }
import socket
s = socket.socket()
rc = s.connect_ex(("127.0.0.1", 8765))
s.close()
raise SystemExit(0 if rc != 0 else 1)
PYCHK
python3 "$ROOT/tests/slowserve.py" "$WORK/src.bin" "$RATE" >"$WORK/slow.log" 2>&1 &
SLOW_PID=$!
cd "$ROOT/ts"
node --no-warnings dist/src/cli.js serve \
  --addr "127.0.0.1:$MDXP_PORT" --engine-addr "127.0.0.1:$ENGINE_PORT" \
  --engine-bin "$WORK/engine" --data "$WORK/data" --root "$WORK/dl" --token tk \
  >"$WORK/mdxp.log" 2>&1 &
MDXP_PID=$!
for _ in $(seq 1 100); do
  curl -sf "http://127.0.0.1:$MDXP_PORT/healthz" >/dev/null 2>&1 && break
  sleep 0.1
done
CLI=(node --no-warnings dist/src/cli.js)
A=(--addr "127.0.0.1:$MDXP_PORT" --token tk)
ok "服务就绪（$(head -1 "$WORK/mdxp.log")）"

echo "== 2. 提交任务并中途暂停 =="
ID=$("${CLI[@]}" add "http://127.0.0.1:${SRC_PORT:-18765}/t40.bin" --save-dir "$WORK/dl" --connections 8 "${A[@]}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
ok "任务已建：$ID"
sleep 4
"${CLI[@]}" pause "$ID" "${A[@]}" >/dev/null
SNAP=$(curl -s -H 'Authorization: Bearer tk' "http://127.0.0.1:$ENGINE_PORT/tasks/$ID")
PAUSED=$(echo "$SNAP" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["status"], d["bytesDone"])')
STATUS=$(echo "$PAUSED" | cut -d' ' -f1)
DONE=$(echo "$PAUSED" | cut -d' ' -f2)
[[ "$STATUS" == "paused" ]] && ok "暂停生效（status=paused, bytesDone=$DONE）" || bad "暂停后状态是 $STATUS"
[[ "$DONE" -gt 0 && "$DONE" -lt "$SIZE" ]] && ok "停在中间（$DONE / $SIZE）" || bad "暂停位置异常：$DONE"

CTL="$WORK/data/ctl/$ID.ctl"
if [[ -f "$CTL" ]]; then
  CTL_DONE=$(python3 -c "import json;c=json.load(open('$CTL'));print(sum(s['done'] for s in c['segments']))")
  DIFF=$((CTL_DONE > DONE ? CTL_DONE - DONE : DONE - CTL_DONE))
  [[ "$DIFF" -lt 200000 ]] && ok "控制文件进度与库一致（差 ${DIFF}B）" || bad "控制文件与库差 ${DIFF}B，进度没实时落盘"
else
  bad "暂停后控制文件不存在，无法续传"
fi

echo "== 3. 续传并等完成 =="
"${CLI[@]}" resume "$ID" "${A[@]}" >/dev/null
for _ in $(seq 1 120); do
  ST=$(curl -s -H 'Authorization: Bearer tk' "http://127.0.0.1:$ENGINE_PORT/tasks/$ID" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')
  [[ "$ST" == "completed" || "$ST" == "error" ]] && break
  sleep 1
done
[[ "$ST" == "completed" ]] && ok "续传完成（status=completed）" || bad "最终状态 $ST"

echo "== 4. 结果核对 =="
DST_MD5=$(md5sum "$WORK/dl/t40.bin" | cut -d' ' -f1)
[[ "$DST_MD5" == "$SRC_MD5" ]] && ok "MD5 一致（$DST_MD5）" || bad "MD5 不一致：$DST_MD5 != $SRC_MD5"
[[ ! -f "$CTL" ]] && ok "控制文件已清理" || bad "控制文件残留"
FINAL=$(curl -s -H 'Authorization: Bearer tk' "http://127.0.0.1:$ENGINE_PORT/tasks/$ID" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["finalPath"], d["finishedAt"]>0)')
[[ "$FINAL" == "$WORK/dl/t40.bin True" ]] && ok "finalPath 与 finishedAt 已落库" || bad "finalPath/finishedAt 异常：$FINAL"

STATS=$("${CLI[@]}" stats "${A[@]}")
echo "  stats: $STATS"

echo
echo "== 结果：$pass 通过 / $fail 失败 =="
[[ "$fail" -eq 0 ]]
