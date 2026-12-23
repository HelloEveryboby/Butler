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
前端      web/apps/music-player/src/*.ts  ── bun build ──▶  app.js（单文件 IIFE）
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

## 2.1 前端是 TypeScript，产物还是三个静态文件

源码在 `web/apps/music-player/src/`，十一个模块，边界按「谁改谁」划：

| 模块 | 负责 | 不负责 |
| :--- | :--- | :--- |
| `player.ts` | 队列、播放/暂停、上下首、进度、音量、随机循环 | 任何 DOM 外观 |
| `deck.ts` | 唱机面板：封面、曲名、进度条、五个键、音量 | 自己记播放状态 |
| `list.ts` | 曲库/最近/歌单的行渲染与空态 | 发请求 |
| `lyrics.ts` | `.lrc` 解析结果的展示与滚动高亮 | 自己算时间 |
| `spectrum.ts` | Canvas 频谱（真分析器，拿不到就时间波形） | 音频播放 |
| `accent.ts` | 封面取色、兜底哈希配色 | 布局 |
| `api.ts` | `/api/music/*` 的类型化封装，令牌注入 | 业务判断 |
| `state.ts` | 全局状态与「当前可见列表」 | 副作用 |
| `format.ts` | 纯函数：`m:ss`、LRC 解析、搜索过滤、循环三态 | 碰 DOM |
| `dom.ts` | 取节点、造节点、提示条、弹层 | 业务 |
| `main.ts` | 接线：目录、扫描、歌单、快捷键、媒体键、启动 | — |

三条约定：

1. **界面不记播放状态**。`Player` 是唯一真相，`deck / list / lyrics / spectrum`
   订阅 `track / playing / time / volume / mode` 事件后自己重画；
2. **`format.ts` 里只放纯函数**，所以能被 `bun test` 直接跑，不用起浏览器；
3. **产物仍然是一个 `app.js`**。不引运行时依赖：面板的 CSP 是 `default-src 'self'`，
   离线单文件版还要能双击打开，`node_modules` 在浏览器里没有意义。

```bash
cd web
bun run typecheck            # 含 apps/music-player（strict + noUnusedLocals）
bun run test:music           # 16 项纯函数单测
bun run build:music          # src/*.ts → butler/core/music/ui/app.js

cd ..
python3 scripts/build_music_standalone.py 音乐播放器.html   # 三件套内联成单文件
```

改完前端一定要重跑这两条命令的最后一步，否则单文件版还是旧的。

---

## 2.2 离线单文件版也能连回 Butler

`音乐播放器.html` 双击就是本地模式（选文件即听，不上传、不索引）。想让它用家里那份曲库时，点顶栏 **连接 Butler**，填「地址 + 访问令牌」，验过一次 `/api/music/status` 才切模式：

- 地址：`butler open` 打印的那个（默认 `127.0.0.1:5001`，开了 https 就写 `https://`）。
- 令牌：仓库里的 `data/api_token`（43 位随机串，权限 0600）。
- 连上后曲库、封面、歌词、歌单、最近播放全部走服务端；断开就刷新页面，回到本地模式。
- 失败不会留半连接状态：地址或令牌错、网关没起，都会原样退回本地模式并给出原因。

**为什么要动服务端**：`file://` 页面的 `Origin` 是字面量 `null`，浏览器的 `fetch` 会被同源策略拦掉（`<audio src>` 不受限，所以「能放歌但列表是空的」）。因此新增 `MusicCorsMiddleware`（`butler/core/music/router.py`），只对 `/api/music/*` 回显 `Origin`，预检直接 `204`：

```python
# 只覆盖音乐路径；鉴权仍是 ?token=，不带 Cookie，所以不开 allow_credentials
# 装在最外层（FastAPI 里后 add 的在外面），错误响应也带得上跨域头
app.add_middleware(MusicCorsMiddleware)
```

边界说清楚：这层头只加在 `/api/music/*`；别的接口不加，普通网页借不到。真正的门槛还是令牌——没令牌一律 401（且 401 也带跨域头，否则浏览器只会报「CORS 错误」，让人误以为是配置问题）。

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
- 每个文件入库时记一个 `status`，四态分开（见下节），**不合并成「不支持」**。

## 4.1 四种格式，四种处置

把「播不了」当成一种状态是最容易犯的错：用户会去装解码器，而真正该做的是回平台导文件。
所以扫描时就分成四类，各自有明确出路。

| status | 怎么判出来 | 处置 |
| :--- | :--- | :--- |
| `playable` | 文件头命中 flac/mp3/ogg/wav/mp4 | 直接走 Range 流，bit-perfect |
| `transcode` | 文件头命中 ape/dsf/dff/aiff/wma | ffmpeg 按需转，转完缓存 |
| `protected` | 后缀是 ncm / qmc* / mflac / mgg / kgm / kwm / xm … | 加密容器，任何转码器都解不了 |
| `unknown` | 后缀自称能播，文件头却认不出任何容器 | 多半是加密文件被改名，或下载不完整 |

第三类必须单独存在。它们是平台的加密壳，里面可能是 FLAC 也可能是 MP3，
**不是编码问题**：装多少解码器都没用，只能在客户端内重新导出成通用格式。
界面上标成灰色徽标「加密文件」，点下去弹一句该去哪儿导，而不是静默失败。

第四类是真实用户教会我们加的：有人把酷狗下下来的 `.kgg` 手动改成 `.kgg.flac`，
只看后缀的写法会判成「能播」，然后播放器一声不响地失败——比直接说「加密的」更糟。
所以 `file_status()` **先看后缀，再用文件头确认**（`sniff_container()` 只读前 12 字节，
开销可以忽略）：后缀能撒谎，文件头不能。
`renamed_from_protected()` 还能从 `歌.kgg.flac` 这种双后缀里认出原本的 `.kgg`，
把提示说得更具体。这类文件照样扫进曲库、标灰、标「疑似改名」，不让它凭空消失。

实测样本（酷狗 KGG，50MB，前 200KB 里 256 种字节均匀分布、找不到 `fLaC` 魔数）：

| 检查 | 结果 |
| :--- | :--- |
| `ffprobe -show_streams` | 报 `codec_name=flac`，但 `sample_rate=0`、`channels=0`、`duration=N/A` |
| `ffmpeg -i … -t 5 -f null -` | 退出码 1，`Output file #0 does not contain any stream` |
| `sniff_container()` | `None` → `status=unknown` → 流端点 **415** |

`ffprobe` 那行 `codec_name=flac` 是它的猜测（它也会参考扩展名），别被它骗了：
`sample_rate=0` 已经说明 streaminfo 是密文。判定能不能播，要看能不能真解出一帧。

## 4.2 转码：按需、缓存、不动原文件

`butler/core/music/transcode.py`。三条原则：

1. **原文件只读**，产物一律落 `~/.cache/butler/music/`，删了随时重建；
2. **无损源转无损**：APE / AIFF / WV / TAK / TTA → FLAC（不回退到有损）；
   有损源（WMA / MPC）→ AAC 192k；
3. **DSD 必须降采样**：`.dsf/.dff` 转 88.2kHz PCM。这是格式决定的，不是"不支持"，
   代价是文件变大（约 1.4 倍），界面上会说明。

缓存键是 `sha1(路径 + mtime + 大小 + 目标格式)`，源文件一改旧产物自动失效。
默认预算 5GB，超了按最久未用删。

没有 ffmpeg 时**不假装支持**：`/api/music/status` 里 `transcode.available` 为 false，
流端点返回 503 并附一句安装提示；加密文件与认不出文件头的文件都返回 415 + 对应 `hint`。

```bash
# 首次转码 vs 二次命中
ape → flac   0.14s → 0.002s（缓存）
```

这是**截图管线的坑之外，唯一需要外部二进制的地方**。分发时建议让用户自己
`apt install ffmpeg`，而不是打包进去——GPL 构建会传染项目许可。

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

第七屏不是把播放器塞进 `#view`：`#view` 每次切屏都被 `replaceChildren` 清空，iframe 一离开文档就丢了 browsing context，音乐立刻断。所以 iframe 挂在 body 上的 `#music-stage`（fixed），尺寸跟着 `#view` 的 rect 同步，切屏只是把它藏起来——**切到「对话」再回来，还在放同一首**（e2e 有断言）。

挂载路径也只有一处真相：`/api/music/status` 返回 `ui_path`，面板拿它拼 iframe、CLI 拿 `UI_PATH` 拼地址。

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
pytest tests/unit/test_music_library.py -q     # 22 项：标签/增量/Range/歌单/API/跨域/挂载路径
cd web && bun test apps/music-player            # 16 项纯函数：fmtTime / LRC / 过滤 / 配色
cd web && bun run typecheck                     # 含播放器的 strict 类型检查
```

**交互验收**（截图证明不了「点了有反应」，这个用 CDP 发可信点击/按键）：

```bash
# 终端 A：网关   终端 B：headless Chromium（带调试端口）
python3 -m uvicorn butler.core.api:app --port 5057
chromium --headless=new --remote-debugging-port=9222 --autoplay-policy=no-user-gesture-required \
         --no-sandbox --user-data-dir=/tmp/cdp-profile about:blank

# 终端 C：跑验收（29 项，含音频真的在走、面板第七屏切屏不停、离线单文件版连回网关）
node scripts/e2e_music_player.mjs "$(cat /tmp/tok.txt)" /tmp
# 单文件版不在仓库根时：BUTLER_STANDALONE=/path/音乐播放器.html node scripts/e2e_music_player.mjs ...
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
