#!/usr/bin/env bash
# 补齐 harness 权限测试所缺的 bwrap —— 不需要 root，不改系统目录。
#
# 为什么需要这个脚本：bwrap 是内核级隔离的唯一现实后端，但很多目标机（容器、
# 没装包的最小镜像、无 root 的云主机）都没有它。检查一旦"没装就跳过"，真实隔离
# 就永远没被验证过。所以这里把"装"这一步也变成可执行的东西。
#
# 用法：
#   scripts/install-bwrap.sh              # 装到 ~/opt/bwrap
#   scripts/install-bwrap.sh --prefix DIR # 换目录
#   source scripts/install-bwrap.sh       # 装完自动把 PATH 导进当前 shell
#
# 注意：非 root 安装拿不到 setuid 位，走的是非特权 user namespace。若宿主禁了
# unprivileged userns，bwrap 仍会失败——这时脚本会明确告诉你去改什么，而不是假装成功。
set -euo pipefail

PREFIX="${HOME}/opt/bwrap"
MIRRORS=(
  "http://mirrors.aliyun.com/ubuntu"
  "http://mirrors.ustc.edu.cn/ubuntu"
  "http://mirrors.tuna.tsinghua.edu.cn/ubuntu"
  "http://archive.ubuntu.com/ubuntu"
)

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

# 1. 已经有就直接用
if command -v bwrap >/dev/null 2>&1; then
  say "✓ 已有 bwrap：$(command -v bwrap) ($(bwrap --version 2>/dev/null || echo '版本未知'))"
  exit 0
fi

# 2. 前置条件：非特权 userns 是我们唯一的依靠（非 root 装不出 setuid 位）
say "== 前置检查 =="
if [ "$(id -u)" -ne 0 ]; then
  if [ -e /proc/sys/kernel/unprivileged_userns_clone ] && [ "$(cat /proc/sys/kernel/unprivileged_userns_clone)" != "1" ]; then
    die "宿主禁了非特权 user namespace（kernel.unprivileged_userns_clone=0）。非 root 无法启用 bwrap，需要管理员执行：
    sysctl -w kernel.unprivileged_userns_clone=1"
  fi
  if ! unshare -Urm true 2>/dev/null; then
    die "无法创建 user+mount namespace（容器里常见）。需要宿主放开 seccomp/AppArmor 对 unshare 的限制，或改用特权容器。"
  fi
  say "  非特权 userns 可用（非 root 模式）"
else
  say "  以 root 运行，将尝试设置 setuid 位（更强）"
fi

# 3. 挑一个能连上的镜像
say "== 选择镜像 =="
POOL=""
for m in "${MIRRORS[@]}"; do
  if curl -fsS --max-time 6 "${m}/pool/main/b/bubblewrap/" -o /tmp/bwrap-index.html 2>/dev/null; then
    POOL="${m}/pool/main/b/bubblewrap"
    say "  可用：$m"
    break
  fi
done
[ -n "$POOL" ] || die "所有镜像都连不上（需要出网才能补齐）"

# 4. 选版本：**不能取最新**。镜像上的最新包常常要求比宿主更新的 glibc
#    （实测 0.13.1 要 glibc 2.38，而 Ubuntu 22.04 只有 2.35），
#    所以这里逐个候选真跑一次 `bwrap --version`，第一个跑得起来的就是对的版本。
say "== 选择可用版本 =="
CANDIDATES=$(grep -o 'bubblewrap_[0-9][^"]*_amd64\.deb' /tmp/bwrap-index.html | sort -uV -r)
[ -n "$CANDIDATES" ] || die "索引里找不到 amd64 包"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
GLIBC=$(getconf GNU_LIBC_VERSION 2>/dev/null || echo "未知")

GOOD=""
LASTWHY=""
for deb in $CANDIDATES; do
  curl -fsSL --max-time 30 -o "$TMP/$deb" "$POOL/$deb" || { LASTWHY="$deb 下载失败"; continue; }
  rm -rf "$TMP/x"; mkdir -p "$TMP/x"
  dpkg-deb -x "$TMP/$deb" "$TMP/x" 2>/dev/null || { LASTWHY="$deb 解包失败"; continue; }
  if ! "$TMP/x/usr/bin/bwrap" --version >/dev/null 2>"$TMP/err"; then
    LASTWHY="$deb 跑不起来：$(head -1 "$TMP/err")"
    continue
  fi
  GOOD="$TMP/x"
  say "  选中 $deb（bwrap $("$TMP/x/usr/bin/bwrap" --version 2>/dev/null)，宿主 glibc $GLIBC）"
  break
done
[ -n "$GOOD" ] || die "没有能在本机跑的版本。最后的原因：$LASTWHY
  提示：宿主 glibc 是 $GLIBC；若所有包都高于它，需要在同版本的发行版里找包，或从源码编（./configure --disable-selinux）。"

say "== 安装到 $PREFIX =="
rm -rf "$PREFIX"
mkdir -p "$PREFIX"
cp -a "$GOOD/usr" "$PREFIX/"

BWRAP="$PREFIX/usr/bin/bwrap"
[ -x "$BWRAP" ] || die "安装后没有可执行的 bwrap"

# 5. 真实自检：起一个最小容器，而不是只看 --version
say "== 自检（真想一次容器）=="
# 用与 harness 相同的 argv 自检（含 --unshare-pid/--unshare-net/--tmpfs /tmp）：
# 不带这些的话，"能挂新 procfs"会在真正执行时变成 EPERM，自检结论就不可信。
REAL=(--ro-bind / / --dev /dev --tmpfs /tmp --die-with-parent --new-session
      --unshare-pid --unshare-ipc --unshare-uts --unshare-net)
if "$BWRAP" "${REAL[@]}" --proc /proc -- /bin/true 2>"$TMP/p.err"; then
  say "  隔离后端可用：proc=mount"
elif grep -q proc "$TMP/p.err" 2>/dev/null && \
     "$BWRAP" "${REAL[@]}" --bind /proc /proc -- /bin/true 2>/dev/null; then
  say "  隔离后端可用：proc=bind（宿主禁挂新 procfs，harness 的 Detect 会自动退化）"
else
  say "  ✗ 自检失败：$(head -2 "$TMP/p.err")"
  die "bwrap 装上了但起不了容器，请按上面的报错处理（常见：seccomp 拦了 clone/unshare）"
fi

say ""
say "完成。把它加进 PATH："
say "  export PATH=\"$PREFIX/usr/bin:\$PATH\""
say "然后验证 harness 侧："
say "  go test ./acceptance -run TestSandboxRealModeMatrix -v"
