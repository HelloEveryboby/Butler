# 本地音乐（AURA）—— 一套内核，两个外壳

> 面板顶部的「音乐」是第七屏；它在桌面上的独立窗口是 `butler music --desktop`。
> 两者加载的是**同一份界面**、同一个内核、同一套接口。没有第二套播放器。

---

## 1. 三分钟上手

```bash
# 1) 把目录加进曲库并扫描（只读：不改名、不移动、不写标签）
butler music ~/Music --scan

# 2) 打开播放器（需要另一个终端里 butler tui 正在跑网关）
butler music --open          # 浏览器（带令牌，手机上同局域网也能用）
butler music --desktop       # 独立窗口；装不上 pywebview 会自动退回浏览器

# 3) 只看状态
butler music
```

面板：`butler open` → 左侧第七项「音乐」。

**离线单文件版**（没有后端也能看、能试听）：

```bash
python scripts/build_music_standalone.py 音乐播放器.html
# 双击打开，点「选文件」挑几首歌即可试听；曲库、歌单、歌词这些要接 Butler
```

---

## 2. 它为什么这么分层

```
外壳层   面板第七屏（iframe）      桌面窗口（pywebview + 托盘）
              └──────────┬──────────────┘
                     /ui/music/  （同一份 index.html + app.css + app.js）
                         │  HTTP，Range 分段
内核层            butler/core/music/
   library.py   SQLite 曲库、增量扫描、歌单、播放记录
   tags.py      纯 Python 读 ID3v2 / FLAC / MP4 / WAV 标签与封面（不引入新依赖）
   stream.py    Range 解析与分块读文件
   router.py    /api/music/*（Bearer 或 ?token=）
   desktop.py   pywebview 窗口、托盘、全局媒体键（缺依赖就降级）
```

写第二个播放器是最容易走的一条歪路：改了一处的歌词同步，另一处忘了。
所以这里把「能力」全部放在内核和一份 UI 里，外壳只负责装进去。

---

## 3. 接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| GET | `/api/music/status` | 目录、曲目数、是否在扫描、上次扫描结果 |
| GET | `/api/music/tracks?q=&limit=&offset=&sort=` | 曲库查询（`sort`：artist/title/added/duration） |
| GET | `/api/music/stream/{id}` | **支持 Range**（206），`Accept-Ranges: bytes` |
| GET | `/api/music/cover/{id}` | 封面，带 ETag 与 7 天缓存 |
| GET | `/api/music/lyrics/{id}` | 同名 `.lrc` 的内容 |
| POST | `/api/music/scan` | 后台扫描，返回 `started`；进度看 `status.scanning` |
| POST | `/api/music/folders` | `{action: add|remove|set, path|folders}` |
| GET/POST | `/api/music/playlists` | 列表 / 新建 |
| GET/POST/DELETE | `/api/music/playlists/{id}/tracks` | 歌单曲目增删查 |
| POST | `/api/music/play` | 记一条播放历史 |

**认证的两个口子**：头部 `Authorization: Bearer`，或查询串 `?token=`。
后者是必须的——`<audio src>` 和 `<img src>` 发不了自定义头。令牌来自
`data/api_token`（0600，仅本机可读），代价是它可能出现在本机日志里；
换来的是播放器不用自己做代理。这是个明确的取舍，不是漏配。

---

## 4. 曲库是怎么扫的

- 目录存在 `data/music/library.db` 的 `settings` 表里，可加多个；
- 首次运行如果没配过、`~/Music` 又存在，会替用户先选上（省一步）；
- 增量判断只看 `path + mtime + size`，没变就跳过解析——一万首重扫是秒级；
- 文件消失时把 `missing` 置 1，**不删行**：歌放回来还能认出来；
- 封面按内容 SHA-1 存 `data/music/covers/`，同一张专辑只存一份；
- 支持 `mp3 / flac / m4a / aac / ogg / opus / wav`，**不做转码**；
  系统 WebView 解不了的格式，界面会直说「这首播不了」，而不是假装在放。

---

## 5. 界面上的几处设计说明

| 地方 | 为什么这么做 |
| :--- | :--- |
| 主色从封面里取 | 换歌时整页气质跟着变，这是「精美」最省力也最持久的来源；取不到就用歌名哈希出一个色 |
| 暂停时不画频谱 | 一排 3px 的点只会像噪点。宁可用留白 |
| 进度条必须能拖 | 靠 Range（206）；不支持 Range 的流式实现会让进度条弹回开头 |
| 关掉歌词抽屉用 `hidden` | `.lyrics{display:grid}` 会盖掉 UA 的 `[hidden]`，所以显式写了 `.lyrics[hidden]{display:none}` |
| 面板那一屏用 iframe | 一份 UI 两个壳；令牌通过 `#t=` 递进去，片段不进服务端日志 |
| 第七屏放开 760px 宽度 | 曲库两列在 760 里会挤成手机版，所以 `:has(.music-section)` 单独放开 |

快捷键：`空格` 播放 · `←/→` 前后 5 秒 · `↑/↓` 音量 · `N/P` 切歌 · `M` 静音 · `L` 歌词 · `/` 搜索。

歌词：把 `歌名.lrc` 放在音频**同目录、同文件名**，重新扫描即可；点任意一句跳到那句。

---

## 6. 桌面窗口的边界

`butler music --desktop` 用 pywebview（系统 WebView，体积几 MB），可选托盘与全局媒体键：

| 能力 | 依赖 | 缺了会怎样 |
| :--- | :--- | :--- |
| 独立窗口 | `pip install pywebview` | 自动退回浏览器打开 |
| 托盘 | `pystray` + `pillow` | 没有托盘，窗口照常 |
| 全局媒体键 | `pynput` | 只有页面聚焦时的快捷键 |

Electron 能做的这里也能做，但 150MB 的运行时对「一个本地播放器」不划算；
Tauri 要 Rust 工具链与各平台签名，等真的要发安装包再上。

---

## 7. 测试与验收

```bash
pytest tests/unit/test_music_library.py -q     # 20 项：标签/增量/Range/歌单/API
```

真机验收清单（本次已跑过，样本见 `data/music`）：

1. `butler music /tmp/music-demo --scan` → 8 首、96ms、封面与时长都对；
2. `curl -H "Range: bytes=100-199" .../stream/1` → `206`，`Content-Range: bytes 100-199/1553480`；
3. 中文文件名不再 500（`Content-Disposition` 用 RFC 5987 的 `filename*`）；
4. 面板第七屏与独立窗口都加载 `/ui/music/`，`X-Frame-Options` 只对该路径放宽到 `SAMEORIGIN`。

---

## 8. 已知限制（明确写出来，别猜）

- **不写标签、不改文件名、不移动文件**：曲库是你目录的索引，不是管理者；
- **不转码**：格式能不能播取决于系统 WebView 的解码器；
- **不做云同步 / 在线音源**：只读本地磁盘，不联网；
- **曲库上限**：单进程 SQLite，几万首没问题；十万级以上要另做分页策略；
- **手机端**：同局域网可访问，但手机浏览器的后台播放策略各不相同，锁屏控制以 MediaSession 支持为准。
