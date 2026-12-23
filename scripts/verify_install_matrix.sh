#!/usr/bin/env bash
# scripts/verify_install_matrix.sh
# 第 13 轮（安装与升级回归矩阵）一键复现脚本。
#
# 在多个 Python 版本 × 多种安装形态下做干净安装 + CLI 冒烟：
#   - 默认安装          pip install -e .
#   - [api] / [office] / [audio] / [all]
#   - Python 3.11 / 3.12 / 3.13（需本机已装对应解释器，否则跳过并提示）
#
# 用法：
#   scripts/verify_install_matrix.sh                 # 跑默认 + 4 个 extras 的冒烟
#   EXTRAS="api office" scripts/verify_install_matrix.sh
#   PYTHONS="3.11 3.12" scripts/verify_install_matrix.sh
#
# 冒烟命令：butler --help / butler doctor / butler config check / python -m butler --help
# 全部返回 0 才算通过。对应整改方案：docs/REMAINING_PLAN.md -> P1-4。

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

EXTRAS="${EXTRAS:-default api office audio all}"
PYTHONS="${PYTHONS:-3.11 3.12 3.13}"
WORK="${WORK_DIR:-$ROOT/.venv-matrix}"
KEEP="${KEEP:-0}"

PASS=0
FAIL=0
SKIP=0
declare -a REPORT=()

log() { printf '%s\n' "$*"; }

find_python() {
  local ver="$1"
  if [ "$ver" = "current" ]; then
    command -v python3
    return 0
  fi
  for cand in "python${ver}" "python${ver%%.*}.${ver##*.}"; do
    if command -v "$cand" >/dev/null 2>&1; then
      command -v "$cand"
      return 0
    fi
  done
  return 1
}

smoke() {
  local py="$1" venv="$2" label="$3"
  local bin="$venv/bin"
  local cmd
  for cmd in "butler --help" "butler doctor" "butler config check" "$bin/python -m butler --help"; do
    # venv 内命令统一用 venv 的 python 解释器环境
    if ! ( PATH="$bin:$PATH" PYTHONPATH="$ROOT" "$bin/python" -m pip --version >/dev/null 2>&1 ); then
      log "  [skip] $label: pip 不可用"
      return 2
    fi
    local full="$cmd"
    case "$cmd" in
      butler*) full="$bin/$cmd" ;;
    esac
    if ! ( PATH="$bin:$PATH" PYTHONPATH="$ROOT" $full ) >/dev/null 2>&1; then
      log "  [fail] $label: \`$cmd\` 返回非 0"
      return 1
    fi
    log "  [ok]   $label: \`$cmd\`"
  done
  return 0
}

log "== Butler 安装矩阵验证 =="
log "工作目录: $WORK"

for ver in $PYTHONS; do
  if ! PY="$(find_python "$ver")"; then
    log "[skip] Python $ver 未安装，跳过"
    SKIP=$((SKIP + 1))
    REPORT+=("python$ver: SKIP (解释器缺失)")
    continue
  fi
  for extra in $EXTRAS; do
    label="py$ver + $extra"
    venv="$WORK/py${ver//./}-$extra"
    rm -rf "$venv"
    if ! "$PY" -m venv "$venv" >/dev/null 2>&1; then
      # 某些环境缺 ensurepip：退化为无 pip venv + 外部 pip 引导
      "$PY" -m venv --without-pip "$venv" >/dev/null 2>&1 || {
        log "[skip] $label: 无法创建 venv"
        SKIP=$((SKIP + 1))
        REPORT+=("$label: SKIP (venv 创建失败)")
        continue
      }
      if ! python3 -m pip --python "$venv/bin/python" install --quiet --upgrade pip setuptools wheel >/dev/null 2>&1; then
        log "[skip] $label: pip 引导失败"
        SKIP=$((SKIP + 1))
        REPORT+=("$label: SKIP (pip 引导失败)")
        continue
      fi
    fi

    log "-- $label: 安装中 --"
    local_spec="."
    [ "$extra" != "default" ] && local_spec=".[${extra}]"
    if ! "$venv/bin/python" -m pip install --quiet "$local_spec" >/dev/null 2>&1; then
      log "  [fail] $label: 安装失败"
      FAIL=$((FAIL + 1))
      REPORT+=("$label: FAIL (安装失败)")
      rm -rf "$venv"
      continue
    fi

    smoke "$PY" "$venv" "$label"
    rc=$?
    if [ $rc -eq 0 ]; then
      PASS=$((PASS + 1))
      REPORT+=("$label: PASS")
    elif [ $rc -eq 2 ]; then
      SKIP=$((SKIP + 1))
      REPORT+=("$label: SKIP (pip 不可用)")
    else
      FAIL=$((FAIL + 1))
      REPORT+=("$label: FAIL (冒烟)")
    fi

    [ "$KEEP" = "1" ] || rm -rf "$venv"
  done
done

log ""
log "== 矩阵结果 =="
for line in "${REPORT[@]}"; do log "  $line"; done
log "PASS=$PASS FAIL=$FAIL SKIP=$SKIP"

[ "$FAIL" -eq 0 ] || exit 1
exit 0
