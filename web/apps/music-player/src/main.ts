/**
 * 接线处：把 Player / Deck / 列表 / 歌词 / 频谱 装到一起，再补上目录、扫描、歌单、
 * 快捷键、系统媒体键这些「页面级」能力。
 *
 * 一份代码跑三个地方：
 *   - 面板第七屏：iframe 加载 `/ui/music/#t=<token>`
 *   - 桌面窗口：pywebview 加载同一个地址
 *   - 离线单文件：`file://` 打开，自动降级为「选文件试听」
 */

import { CoverArt } from "./accent";
import { api, apiUrl } from "./api";
import { Deck } from "./deck";
import { $, el, sheet, toast } from "./dom";
import { renderList, paintActiveRow, type ListActions, type ListContext } from "./list";
import { LyricsView } from "./lyrics";
import { Player } from "./player";
import { Spectrum } from "./spectrum";
import { MODE, currentItems, state } from "./state";
import type { Tab, Track } from "./types";

const TOKEN_KEY = "butler.ui.token";
const BASE_KEY = "butler.ui.base";

/* --------------------------------------------------------------- 令牌 / 地址 */

function adoptToken(): void {
  const raw = location.hash.replace(/^#/, "");
  if (raw) {
    const params = new URLSearchParams(raw);
    const fromHash = params.get("t") ?? params.get("token");
    if (fromHash) {
      state.token = fromHash;
      try {
        sessionStorage.setItem(TOKEN_KEY, fromHash);
      } catch {
        /* 隐私模式忽略 */
      }
      history.replaceState(null, "", location.pathname + location.search);
    }
  }
  if (!state.token) {
    try {
      state.token = sessionStorage.getItem(TOKEN_KEY) ?? "";
    } catch {
      state.token = "";
    }
  }
  if (!state.token) {
    try {
      // 同源 iframe：面板把令牌放在自己的 sessionStorage 里，直接借用，不用用户再抄一次
      state.token = window.parent.sessionStorage.getItem(TOKEN_KEY) ?? "";
    } catch {
      state.token = "";
    }
  }
  try {
    const stored = (localStorage.getItem(BASE_KEY) ?? "").replace(/\/+$/, "");
    // 只有离线单文件版才用外部基址；同源页面（面板/桌面壳）永远走相对路径
    state.base = MODE === "local" ? stored : "";
  } catch {
    state.base = "";
  }
}

/* --------------------------------------------------------------- 组件装配 */

const audio = $<HTMLAudioElement>("audio");
const art = new CoverArt($<HTMLImageElement>("cover-img"), $("cover"), $("cover-initial"));

function coverUrl(track: Track): string | null {
  if (state.mode !== "server" || !track.has_cover || typeof track.id !== "number") return null;
  return apiUrl(`/cover/${track.id}`);
}

function resolveSrc(track: Track): string | null {
  const file = track.key ? state.localFiles.get(track.key) : undefined;
  if (file) return URL.createObjectURL(file);
  if (typeof track.id !== "number") return null;
  return apiUrl(`/stream/${track.id}`);
}

const player = new Player(audio, {
  resolveSrc,
  recordPlay(track) {
    if (state.mode !== "server" || typeof track.id !== "number") return;
    void api.recordPlay(track.id).catch(() => {
      /* 记录失败不影响播放 */
    });
  },
  loadLyrics(track) {
    void lyrics.load(track);
  },
});

const deck = new Deck(player, art, { coverUrl });
const lyrics = new LyricsView($("lyrics"), $("lyrics-body"), $<HTMLButtonElement>("btn-lyrics"), $("lyrics-close"), player);
const spectrum = new Spectrum($<HTMLCanvasElement>("spectrum"), audio);

/* --------------------------------------------------------------- 列表动作 */

const actions: ListActions = {
  play(queue, kind, index) {
    player.setQueue(queue, kind);
    player.playAt(index);
  },
  addToPlaylist(track) {
    openPlaylistPicker(track);
  },
  openPlaylist(id) {
    void openPlaylist(id);
  },
  backToPlaylists() {
    state.playlistId = null;
    renderList(listCtx);
  },
  createPlaylist() {
    void createPlaylistFlow();
  },
  startScan() {
    void scan();
  },
  openFolders() {
    openFolders();
  },
  pickLocalFiles() {
    pickLocalFiles();
  },
  connect() {
    openConnect();
  },
};

const listCtx: ListContext = { player, actions };

/* --------------------------------------------------------------- 事件订阅 */

player.on("track", () => {
  deck.paintTrack();
  deck.paintPlaying();
  renderList(listCtx);
  paintMediaSession();
});
player.on("playing", () => {
  deck.paintPlaying();
  paintActiveRow(player);
  spectrum.setPlaying(player.playing);
});
player.on("time", () => {
  deck.paintTime();
  lyrics.sync(player.currentTime);
});
player.on("volume", () => deck.paintVolume());
player.on("mode", () => deck.paintMode());

/* --------------------------------------------------------------- 状态栏 */

function paintStatus(): void {
  const bar = $("statusbar");
  const hint = "空格 播放 · ← → 快退快进 · L 歌词 · / 搜索";
  if (state.mode === "local") {
    bar.replaceChildren(
      el("span", null, "离线预览模式 · 文件不上传"),
      el("span", "hint", "选文件后可直接试听"),
    );
    return;
  }
  const status = state.status;
  if (!status) {
    bar.replaceChildren(el("span", null, "正在连接 Butler…"));
    return;
  }
  const bits = [`曲库 ${status.tracks} 首`, `${status.folders.length} 个目录`];
  if (status.scanning) bits.push("扫描中…");
  else if (status.last_scan?.duration_ms !== undefined) {
    bits.push(`上次扫描 ${(status.last_scan.duration_ms / 1000).toFixed(1)}s`);
  }
  bar.replaceChildren(el("span", null, bits.join(" · ")), el("span", "hint", hint));
  $("stat").textContent = `${status.tracks} 首`;
}

/* --------------------------------------------------------------- 曲库加载 */

async function loadLibrary(): Promise<void> {
  const [tracks, status] = await Promise.all([api.tracks(2000), api.status()]);
  state.library = tracks.items ?? [];
  state.status = status.status;
  state.online = true;
  $("cnt-library").textContent = String(status.status.tracks ?? state.library.length);
  paintStatus();

  if (!player.current) {
    if (state.library.length) {
      deck.paintIdle("选一首开始", `${state.library.length} 首在库 · 点右侧任意一首`);
    } else {
      deck.paintIdle("曲库还是空的", "把音乐放进目录，点右上「扫描」");
    }
    art.fallback({ title: "AURA", artist: "" });
  }
  player.setQueue(currentItems(), state.tab);
  renderList(listCtx);
}

async function loadPlaylists(): Promise<void> {
  if (state.mode === "local") {
    state.playlists = [];
    return;
  }
  const data = await api.playlists();
  state.playlists = data.items ?? [];
}

async function openPlaylist(id: number): Promise<void> {
  state.playlistId = id;
  try {
    const data = await api.playlistTracks(id);
    state.playlistTracks = data.items ?? [];
  } catch (error) {
    toast(`读不到歌单：${(error as Error).message}`);
    return;
  }
  player.setQueue(currentItems(), "playlists");
  renderList(listCtx);
}

async function createPlaylistFlow(): Promise<void> {
  if (state.mode === "local") {
    toast("离线模式不能存歌单，接入 Butler 后可用");
    return;
  }
  const name = window.prompt("歌单名字", "新歌单");
  if (!name) return;
  try {
    await api.createPlaylist(name);
    await loadPlaylists();
    await switchTab("playlists");
    toast(`已建「${name}」`);
  } catch (error) {
    toast(`建不了歌单：${(error as Error).message}`);
  }
}

function openPlaylistPicker(track: Track): void {
  if (state.mode === "local") {
    toast("离线模式不能存歌单，接入 Butler 后可用");
    return;
  }
  if (typeof track.id !== "number") return;
  const trackId = track.id;
  const layer = sheet();
  layer.card.append(el("h3", null, "加入歌单"));
  layer.card.append(el("p", "lead", `《${track.title || "未命名"}》`));

  if (!state.playlists.length) {
    const only = el("button", "btn", "先建一个歌单");
    only.type = "button";
    only.addEventListener("click", () => {
      layer.close();
      void createPlaylistFlow();
    });
    layer.card.append(only);
    return;
  }

  for (const playlist of state.playlists) {
    const item = el("div", "folder-item");
    item.append(el("span", null, `${playlist.name} · ${playlist.count} 首`));
    const add = el("button", null, "＋");
    add.type = "button";
    add.addEventListener("click", async () => {
      try {
        await api.addToPlaylist(playlist.id, trackId);
        layer.close();
        await loadPlaylists();
        if (state.playlistId === playlist.id) await openPlaylist(playlist.id);
        toast(`已加到「${playlist.name}」`);
      } catch (error) {
        toast(`加不进去：${(error as Error).message}`);
      }
    });
    item.append(add);
    layer.card.append(item);
  }
}

/* --------------------------------------------------------------- 目录 / 扫描 */

function openFolders(): void {
  const layer = sheet();
  layer.card.append(el("h3", null, "音乐目录"));
  layer.card.append(el("p", "lead", "只读：扫描只建索引，不改名、不移动、不写标签。可以加多个目录。"));

  if (state.mode === "local") {
    layer.card.append(
      el("p", "lead", "现在是离线预览模式，读不到目录。用 `butler music` 或面板第七屏打开就能扫整库。"),
    );
    const pick = el("button", "btn", "先选文件听听");
    pick.type = "button";
    pick.addEventListener("click", () => {
      layer.close();
      pickLocalFiles();
    });
    layer.card.append(pick);
    return;
  }

  const listBox = el("div");
  layer.card.append(listBox);
  const paint = () => {
    listBox.replaceChildren();
    if (!state.folders.length) {
      listBox.append(el("p", "lead", "还没有目录。"));
      return;
    }
    for (const folder of state.folders) {
      const item = el("div", "folder-item");
      item.append(el("span", null, folder));
      const remove = el("button", null, "×");
      remove.type = "button";
      remove.title = "移除（不会删文件）";
      remove.addEventListener("click", async () => {
        try {
          const data = await api.removeFolder(folder);
          state.folders = data.folders ?? [];
          if (state.status) state.status.folders = state.folders;
          paint();
          paintStatus();
        } catch (error) {
          toast(`移除失败：${(error as Error).message}`);
        }
      });
      item.append(remove);
      listBox.append(item);
    }
  };
  // 目录列表以 status 为准，改完这里同步回 state，避免弹层与状态栏各说各话
  state.folders = state.status?.folders ?? state.folders;
  paint();

  const form = el("div", "folder-add");
  const input = el("input");
  input.placeholder = "/home/you/Music";
  const add = el("button", "btn", "加入");
  add.type = "button";
  const submit = async () => {
    const path = input.value.trim();
    if (!path) return;
    try {
      const data = await api.addFolder(path);
      state.folders = data.folders ?? [];
      if (state.status) state.status.folders = state.folders;
      input.value = "";
      paint();
      paintStatus();
      toast("目录已加入，点「扫描」开始建索引");
    } catch (error) {
      toast((error as Error).message);
    }
  };
  add.addEventListener("click", () => void submit());
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void submit();
  });
  form.append(input, add);
  layer.card.append(form);

  const scanBtn = el("button", "btn", "扫描这些目录");
  scanBtn.type = "button";
  scanBtn.addEventListener("click", () => {
    layer.close();
    void scan();
  });
  layer.card.append(scanBtn);
}

async function scan(): Promise<void> {
  if (state.mode === "local") {
    pickLocalFiles();
    return;
  }
  const button = $<HTMLButtonElement>("btn-scan");
  button.disabled = true;
  try {
    const data = await api.scan(true);
    if (!data.started) {
      toast("已经在扫了，等这一轮结束");
      return;
    }
    toast("开始扫描，扫完会自己刷新");
    await pollScan();
  } catch (error) {
    toast(`扫描失败：${(error as Error).message}`);
  } finally {
    button.disabled = false;
  }
}

async function pollScan(): Promise<void> {
  for (let i = 0; i < 600; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 1200));
    const status = await api.status();
    state.status = status.status;
    state.folders = status.status.folders;
    paintStatus();
    if (!status.status.scanning) {
      await loadLibrary();
      return;
    }
  }
}

/* ------------------------------------------------------------- 本地文件 */

function adoptFiles(files: File[]): void {
  let added = 0;
  for (const file of files) {
    const key = `${file.name}-${file.size}`;
    if (state.localFiles.has(key)) continue;
    state.localFiles.set(key, file);
    const name = file.name.replace(/\.[^.]+$/, "");
    const [left, right] = name.split(/\s+-\s+/);
    state.localTracks.push({
      id: key,
      key,
      title: right || name,
      artist: right ? left : "本地文件",
      album: "",
      duration: 0,
      has_cover: false,
    });
    added += 1;
  }
  if (!added) {
    toast("这些文件已经在列表里了");
    return;
  }
  if (state.mode === "local") {
    state.library = state.localTracks;
  }
  player.setQueue(state.localTracks.slice(), "library");
  if (!player.current) player.playAt(0);
  renderList(listCtx);
  toast(
    state.mode === "local"
      ? `已载入 ${added} 首（离线试听，文件不出本机）`
      : `已载入 ${added} 首临时试听（不入库；要入库请加目录后扫描）`,
  );
}

function pickLocalFiles(): void {
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.accept = "audio/*,.mp3,.flac,.m4a,.aac,.wav,.ogg,.opus";
  input.addEventListener("change", () => {
    const files = [...(input.files ?? [])];
    if (files.length) adoptFiles(files);
  });
  input.click();
}

const AUDIO_NAME = /\.(mp3|flac|m4a|aac|ogg|oga|opus|wav)$/i;

window.addEventListener("dragover", (event) => {
  event.preventDefault();
});
window.addEventListener("drop", (event) => {
  event.preventDefault();
  const dropped = event.dataTransfer?.files;
  if (!dropped || !dropped.length) return;
  const files = [...dropped].filter((file) => file.type.startsWith("audio/") || AUDIO_NAME.test(file.name));
  if (!files.length) {
    toast("没识别到音频文件（支持 mp3 / flac / m4a / aac / ogg / opus / wav）");
    return;
  }
  adoptFiles(files);
});

/* --------------------------------------------------------------- 系统媒体键 */

function paintMediaSession(): void {
  const track = player.current;
  if (!track || !("mediaSession" in navigator)) return;
  try {
    const cover = coverUrl(track);
    navigator.mediaSession.metadata = new MediaMetadata({
      title: track.title || "未命名",
      artist: track.artist || "未知艺术家",
      album: track.album || "",
      artwork: cover ? [{ src: cover, sizes: "512x512" }] : [],
    });
    navigator.mediaSession.setActionHandler("previoustrack", () => player.prev());
    navigator.mediaSession.setActionHandler("nexttrack", () => player.next());
    navigator.mediaSession.setActionHandler("play", () => void player.start());
    navigator.mediaSession.setActionHandler("pause", () => audio.pause());
  } catch {
    /* 不支持就算了 */
  }
}

/* --------------------------------------------------------------- 标签 / 搜索 */

async function switchTab(tab: Tab): Promise<void> {
  state.tab = tab;
  if (tab !== "playlists") state.playlistId = null;
  document.querySelectorAll<HTMLElement>("#tabs .tab").forEach((node) => {
    node.classList.toggle("active", node.dataset.tab === tab);
  });
  if (tab === "recent" && state.mode === "server") {
    try {
      const data = await api.recent(30);
      state.recent = data.items ?? [];
    } catch (error) {
      toast(`读不到播放记录：${(error as Error).message}`);
    }
  }
  if (tab === "playlists" && state.mode === "server") {
    try {
      await loadPlaylists();
      if (state.playlists.length === 1) await openPlaylist(state.playlists[0].id);
    } catch (error) {
      toast(`读不到歌单：${(error as Error).message}`);
    }
  }
  player.setQueue(currentItems(), tab);
  renderList(listCtx);
}

$("tabs").addEventListener("click", (event) => {
  const tab = (event.target as HTMLElement).closest<HTMLElement>(".tab");
  const name = tab?.dataset.tab;
  if (name === "library" || name === "recent" || name === "playlists") void switchTab(name);
});

$("q").addEventListener("input", (event) => {
  state.query = (event.target as HTMLInputElement).value;
  renderList(listCtx);
});

$("btn-keys").addEventListener("click", () => {
  const layer = sheet();
  layer.card.append(el("h3", null, "快捷键"));
  layer.card.append(el("p", "lead", "焦点不在搜索框时生效。"));
  const grid = el("div", "key-list");
  const rows: Array<[string, string]> = [
    ["空格", "播放 / 暂停"],
    ["← →", "后退 / 前进 5 秒"],
    ["↑ ↓", "音量"],
    ["N / P", "下一首 / 上一首"],
    ["M", "静音"],
    ["L", "歌词"],
    ["/ 或 F", "搜索"],
  ];
  for (const [key, label] of rows) grid.append(el("kbd", null, key), el("span", null, label));
  layer.card.append(grid);
  const note = el("p", "lead");
  note.style.marginTop = "16px";
  note.textContent = "点歌词某一行可以直接跳到那一句；把文件拖进窗口也能直接试听。";
  layer.card.append(note);
});

$("btn-connect").addEventListener("click", () => openConnect());
$("btn-folder").addEventListener("click", () => openFolders());
$("btn-scan").addEventListener("click", () => void scan());

/* --------------------------------------------------------------- 快捷键 */

document.addEventListener("keydown", (event) => {
  const active = document.activeElement as HTMLElement | null;
  const typing = !!active && ["INPUT", "TEXTAREA"].includes(active.tagName);
  if (event.key === "Escape") {
    if (typing && active) {
      active.blur();
      return;
    }
    if (lyrics.visible) lyrics.hide();
    return;
  }
  if (typing) return;
  switch (event.key) {
    case " ":
      event.preventDefault();
      player.toggle();
      break;
    case "ArrowRight":
      event.preventDefault();
      player.seek(player.currentTime + 5);
      break;
    case "ArrowLeft":
      event.preventDefault();
      player.seek(player.currentTime - 5);
      break;
    case "ArrowUp":
      event.preventDefault();
      player.setVolume(player.volumePercent + 5);
      break;
    case "ArrowDown":
      event.preventDefault();
      player.setVolume(player.volumePercent - 5);
      break;
    case "n":
    case "N":
      player.next();
      break;
    case "p":
    case "P":
      player.prev();
      break;
    case "m":
    case "M":
      player.toggleMute();
      break;
    case "l":
    case "L":
      lyrics.toggle();
      break;
    case "f":
    case "F":
    case "/":
      event.preventDefault();
      $<HTMLInputElement>("q").focus();
      break;
    default:
      break;
  }
});

window.addEventListener("resize", () => {
  spectrum.resize();
  spectrum.draw();
});

/* ------------------------------------------------------------- 模式与连接 */

const DEFAULT_BASE = "http://127.0.0.1:5001";

/** 本地模式与联网模式的顶栏差异，集中一处改，免得散在 boot 里 */
function applyModeChrome(): void {
  const local = state.mode === "local";
  $("brand-sub").textContent = local ? "离线预览" : "本地音乐";
  $("btn-scan").textContent = local ? "选文件" : "扫描";
  $<HTMLButtonElement>("btn-connect").hidden = !local;
}

/**
 * 离线单文件版连回本机 Butler：
 * 填地址 + 令牌，用一次 /status 验过再切模式，失败就原样退回去，不留半连接状态。
 */
function openConnect(): void {
  const layer = sheet();
  layer.card.append(el("h3", null, "连接 Butler"));
  layer.card.append(
    el(
      "p",
      "lead",
      "接上之后，这里用的就是 Butler 已经索引好的那份曲库：封面、歌词、歌单、播放记录都在服务端，不重新扫一遍。",
    ),
  );

  const form = el("div", "folder-add");
  const url = el("input");
  url.placeholder = DEFAULT_BASE;
  url.value = state.base || DEFAULT_BASE;
  url.spellcheck = false;
  const token = el("input");
  token.type = "password";
  token.placeholder = "访问令牌（data/api_token）";
  const ok = el("button", "btn", "连接");
  ok.type = "button";

  const submit = async () => {
    const base = url.value.trim().replace(/\/+$/, "");
    const value = token.value.trim();
    if (!base || !value) {
      toast("地址和令牌都要填");
      return;
    }
    ok.disabled = true;
    const previous = { base: state.base, token: state.token };
    state.base = base;
    state.token = value;
    try {
      const data = await api.status();
      state.mode = "server";
      state.online = true;
      try {
        localStorage.setItem(BASE_KEY, base);
        sessionStorage.setItem(TOKEN_KEY, value);
      } catch {
        /* 隐私模式忽略 */
      }
      layer.close();
      applyModeChrome();
      await loadLibrary();
      toast(`已连上：${data.status.tracks} 首 · ${data.status.folders.length} 个目录`);
    } catch (error) {
      state.base = previous.base;
      state.token = previous.token;
      const detail = (error as Error).message || "连不上";
      toast(`连不上：${detail}。确认 butler tui 在跑，地址与令牌对得上`);
    } finally {
      ok.disabled = false;
    }
  };

  ok.addEventListener("click", () => void submit());
  token.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void submit();
  });
  form.append(url, token, ok);
  layer.card.append(form);
  layer.card.append(
    el(
      "p",
      "lead",
      "地址以 `butler open` 打印的为准（默认 127.0.0.1:5001，开了 https 就用 https）；令牌在仓库的 data/api_token。",
    ),
  );
}

/* --------------------------------------------------------------- 令牌闸门 */

function showTokenGate(message?: string): void {
  const layer = sheet();
  layer.card.append(el("h3", null, "需要访问令牌"));
  layer.card.append(
    el(
      "p",
      "lead",
      message || "网关要求 Bearer token。可以在终端跑 `butler open`，里面那条链接自带令牌。",
    ),
  );
  const form = el("div", "folder-add");
  const input = el("input");
  input.type = "password";
  input.placeholder = "粘贴 data/api_token 里的令牌";
  const ok = el("button", "btn", "连接");
  ok.type = "button";
  const submit = async () => {
    state.token = input.value.trim();
    try {
      sessionStorage.setItem(TOKEN_KEY, state.token);
    } catch {
      /* 忽略 */
    }
    layer.close();
    await boot();
  };
  ok.addEventListener("click", () => void submit());
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void submit();
  });
  form.append(input, ok);
  layer.card.append(form);
}

/* --------------------------------------------------------------- 启动 */

async function boot(): Promise<void> {
  adoptToken();
  spectrum.resize();
  spectrum.draw();
  deck.paintMode();
  deck.paintVolume();
  deck.paintPlaying();
  deck.paintTime();

  applyModeChrome();
  if (state.mode === "local") {
    deck.paintIdle("还没选歌", "点右上「选文件」，或把歌曲拖进窗口");
    art.fallback({ title: "AURA", artist: "" });
    paintStatus();
    renderList(listCtx);
    return;
  }

  try {
    await loadLibrary();
  } catch (error) {
    const apiError = error as { status?: number; message?: string };
    if (apiError.status === 401) {
      showTokenGate(`令牌不对或没带：${apiError.message ?? ""}`);
      return;
    }
    if (apiError.status === 503) {
      showTokenGate("网关还没配置令牌（data/api_token 不存在）。先跑一次 `butler open` 生成。");
      return;
    }
    $("statusbar").replaceChildren(el("span", null, `连不上网关：${apiError.message ?? ""}`));
    deck.paintIdle("连不上 Butler", "确认 `butler tui` 正在运行，再刷新");
    renderList(listCtx);
  }
}

/* ------------------------------------------------- 桌面壳 / 自动化入口 */

// 桌面壳（pywebview）与自动化测试通过这个对象控制播放，不需要模拟点击
window.__aura = {
  toggle: () => player.toggle(),
  next: () => player.next(),
  prev: () => player.prev(),
  seek: (seconds: number) => player.seek(seconds),
  state: () => ({
    mode: state.mode,
    playing: player.playing,
    track: player.current ? player.current.title : null,
    count: player.queue.length,
    library: state.library.length,
    time: Math.round(player.currentTime * 10) / 10,
    duration: Math.round(player.duration * 10) / 10,
  }),
};

void boot();
