"""``butler music`` —— 音乐内核的命令行入口。

四种用法，覆盖「不想开浏览器」和「不想记路径」两种懒：

    butler music                       # 看曲库状态（目录、多少首、上次扫描）
    butler music ~/Music --scan        # 把目录加进来并扫一遍（默认只加不删）
    butler music --open                # 用浏览器打开（令牌自动带上）
    butler music --desktop             # 开一个独立窗口（pywebview；装不上就退回浏览器）

注意：``--open`` / ``--desktop`` 需要网关在跑（另一个终端 ``butler tui``）。
扫描不需要网关，直接读库。
"""

from __future__ import annotations

import argparse
import sys

from butler.core.music import music_service


def _print_status() -> None:
    status = music_service.status()
    print()
    print("  Butler 音乐")
    print(
        f"  曲库：{status['tracks']} 首 · {status['albums']} 张专辑 · {status['playlists']} 个歌单"
    )
    folders = status.get("folders") or []
    if folders:
        print("  目录：")
        for folder in folders:
            print(f"    · {folder}")
    else:
        print(f"  目录：（未配置）建议：{status['default_folder']}")
    last = status.get("last_scan") or {}
    if last.get("at"):
        print(
            f"  上次扫描：新增 {last.get('added', 0)} / 更新 {last.get('updated', 0)} / "
            f"跳过 {last.get('skipped', 0)} / 用时 {last.get('duration_ms', 0)}ms"
        )
    print(f"  数据库：{status['db']}")
    print(f"  支持格式：{status['supported']}")
    print()
    print("  下一步：butler music --open            浏览器打开（= butler open --path /ui/music/）")
    print("          butler music --desktop --tray  独立窗口（需要 pywebview）")
    print("          面板第七屏「音乐」              同一份播放器，切屏不停")
    print()


def _open_url() -> str:
    from butler.cli.open_cmd import _base_url, _settings
    from butler.core.api_token import ensure_api_token
    from butler.core.music.router import UI_PATH

    base = _base_url(_settings())
    token = ensure_api_token()
    return f"{base}{UI_PATH}#t={token}"


def run_music(args: argparse.Namespace) -> int:
    path = getattr(args, "path", None)
    folders = getattr(args, "folders", None) or []
    for folder in [*folders, *([path] if path else [])]:
        try:
            current = music_service.library.add_folder(str(folder))
            print(f"  已加入目录：{folder}（共 {len(current)} 个）")
        except OSError as exc:
            print(f"  ✗ 目录加不进去：{folder} — {exc}", file=sys.stderr)
            return 1

    if getattr(args, "scan", False) or path or folders:
        stats = music_service.library.scan()
        if not stats.get("ok"):
            print(f"  ✗ {stats.get('error')}", file=sys.stderr)
            return 1
        print(
            f"  扫描完成：新增 {stats['added']} / 更新 {stats['updated']} / "
            f"跳过 {stats['skipped']} / 失效 {stats['removed']} / 出错 {stats['errors']} "
            f"（{stats['duration_ms']}ms，共 {stats['total']} 首）"
        )
        if not getattr(args, "open", False) and not getattr(args, "desktop", False):
            _print_status()
        return 0

    if getattr(args, "desktop", False):
        from butler.core.music.desktop import open_player

        url = _open_url()
        if open_player(url, tray=bool(getattr(args, "tray", False))):
            return 0
        print("  ! 没装 pywebview，退回浏览器打开。装：pip install pywebview", file=sys.stderr)

    if getattr(args, "open", False) or getattr(args, "desktop", False):
        import webbrowser

        url = _open_url()
        print(f"  打开：{url.split('#')[0]}")
        webbrowser.open(url)
        return 0

    _print_status()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="butler music", description="本地音乐播放器")
    parser.add_argument("path", nargs="?", help="要加入并扫描的音乐目录")
    parser.add_argument("--folders", nargs="*", default=[], help="一次加多个目录")
    parser.add_argument("--scan", action="store_true", help="扫描（不传目录就扫已配置的）")
    parser.add_argument("--open", action="store_true", help="用浏览器打开播放器")
    parser.add_argument("--desktop", action="store_true", help="打开独立桌面窗口（pywebview）")
    parser.add_argument(
        "--tray", action="store_true", help="桌面窗口带托盘（需要 pystray + pillow）"
    )
    return run_music(parser.parse_args(argv))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
