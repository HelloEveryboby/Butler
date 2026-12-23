/* AURA · 本地音乐 —— 一份逻辑，跑在两个外壳里
 *
 * server 模式：接 Butler 网关 /api/music（面板第七屏、桌面窗口）
 * local  模式：file:// 直接双击打开时，用文件选择器试听（离线预览）
 *
 * 这里刻意不用任何框架：单文件能跑，构建链就不用跟着播放器一起升级。
 */

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const audio = $("audio");

  const MODE = location.protocol === "file:" ? "local" : "server";

  const state = {
    mode: MODE,
    token: "",
    base: "",
    tracks: [],
    view: [],
    viewKind: "library",
    index: -1,
    current: null,
    playing: false,
    shuffle: false,
    repeat: "off",
    tab: "library",
    query: "",
    recent: [],
    playlists: [],
    playlistId: null,
    playlistTracks: [],
    lyrics: [],
    lyricIndex: -1,
    status: null,
    folders: [],
    localFiles: new Map(),
    localTracks: [],
  };

  /* ------------------------------------------------------------------ 工具 */

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  let toastTimer = 0;
  function toast(message) {
    const node = $("toast");
    node.textContent = message;
    node.hidden = false;
    requestAnimationFrame(() => node.classList.add("show"));
    clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      node.classList.remove("show");
      window.setTimeout(() => {
        node.hidden = true;
      }, 220);
    }, 2200);
  }

  function fmtTime(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
    const total = Math.round(seconds);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  /* ------------------------------------------------------------- 令牌/地址 */

  function adoptToken() {
    const raw = location.hash.replace(/^#/, "");
    if (raw) {
      const params = new URLSearchParams(raw);
      const fromHash = params.get("t") || params.get("token");
      if (fromHash) {
        state.token = fromHash;
        try {
          sessionStorage.setItem("butler.ui.token", fromHash);
        } catch (_) {
          /* 隐私模式忽略 */
        }
        history.replaceState(null, "", location.pathname + location.search);
      }
    }
    if (!state.token) {
      try {
        state.token = sessionStorage.getItem("butler.ui.token") || "";
      } catch (_) {
        state.token = "";
      }
    }
    if (!state.token) {
      try {
        // 同源 iframe：面板把令牌放在自己的 sessionStorage 里，直接借用，不用用户再抄一次
        state.token = window.parent.sessionStorage.getItem("butler.ui.token") || "";
      } catch (_) {
        state.token = "";
      }
    }
    try {
      state.base = localStorage.getItem("butler.ui.base") || "";
    } catch (_) {
      state.base = "";
    }
    state.base = state.base.replace(/\/+$/, "");
  }

  function apiUrl(path) {
    const sep = path.includes("?") ? "&" : "?";
    return `${state.base}/api/music${path}${sep}token=${encodeURIComponent(state.token)}`;
  }

  async function api(path, options = {}) {
    const res = await fetch(apiUrl(path), {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch (_) {
        /* 非 JSON 错误 */
      }
      const error = new Error(detail);
      error.status = res.status;
      throw error;
    }
    return res.json();
  }

  /* --------------------------------------------------------------- 播放列表 */

  function setQueue(items, kind) {
    state.view = items;
    state.viewKind = kind || "library";
    renderList();
  }

  function playAt(index) {
    if (index < 0 || index >= state.view.length) return;
    const track = state.view[index];
    state.index = index;
    state.current = track;
    state.lyricIndex = -1;
    paintNowPlaying();
    renderList();

    if (state.mode === "local") {
      const file = state.localFiles.get(track.key);
      if (!file) {
        toast("文件已不在，请重新选择");
        return;
      }
      audio.src = URL.createObjectURL(file);
    } else {
      audio.src = apiUrl(`/stream/${track.id}`);
      api("/play", { method: "POST", body: JSON.stringify({ track_id: track.id }) }).catch(() => {});
    }
    void start();
    loadLyrics(track);
    paintMediaSession(track);
  }

  async function start() {
    try {
      await audio.play();
    } catch (error) {
      if (error && error.name === "NotAllowedError") {
        toast("浏览器拦了自动播放，点一下播放键");
      } else {
        toast(`播不了：${error.message || "格式可能不被支持"}`);
      }
    }
  }

  function toggle() {
    if (!state.current) {
      if (state.view.length) playAt(0);
      return;
    }
    if (audio.paused) void start();
    else audio.pause();
  }

  function step(delta) {
    if (!state.view.length) return;
    let next;
    if (state.shuffle) {
      if (state.view.length === 1) next = 0;
      else {
        do {
          next = Math.floor(Math.random() * state.view.length);
        } while (next === state.index);
      }
    } else {
      next = state.index + delta;
      if (next < 0) next = state.view.length - 1;
      if (next >= state.view.length) next = 0;
    }
    playAt(next);
  }

  function onEnded() {
    if (state.repeat === "one") {
      audio.currentTime = 0;
      void start();
      return;
    }
    if (state.repeat === "off" && !state.shuffle && state.index === state.view.length - 1) {
      audio.pause();
      return;
    }
    step(1);
  }

  /* --------------------------------------------------------------- 界面渲染 */

  function paintNowPlaying() {
    const track = state.current;
    const deck = document.querySelector(".deck");
    deck.classList.toggle("playing", state.playing && !!track);
    $("btn-play").textContent = state.playing ? "❚❚" : "▶";
    $("btn-play").classList.toggle("playing", state.playing);

    if (!track) return;
    $("now-title").textContent = track.title || "未命名";
    const parts = [track.artist || "未知艺术家"];
    if (track.album) parts.push(`《${track.album}》`);
    if (track.year) parts.push(track.year);
    $("now-meta").textContent = parts.join(" · ");

    applyCover(track);
    $("t-all").textContent = fmtTime(track.duration);
  }

  const colorCache = new Map();

  function applyCover(track) {
    const img = $("cover-img");
    const cover = $("cover");
    const initial = $("cover-initial");
    initial.textContent = (track.title || "♪").trim().charAt(0).toUpperCase() || "♪";

    if (state.mode === "server" && track.has_cover) {
      const src = apiUrl(`/cover/${track.id}`);
      if (img.getAttribute("src") !== src) {
        img.hidden = true;
        img.onload = () => {
          img.hidden = false;
          cover.classList.add("has-art");
          extractAccent(img, track.id);
        };
        img.onerror = () => {
          img.hidden = true;
          cover.classList.remove("has-art");
          applyFallbackPalette(track);
        };
        img.src = src;
      } else if (img.complete && !img.hidden) {
        cover.classList.add("has-art");
        extractAccent(img, track.id);
      }
      return;
    }
    img.hidden = true;
    img.removeAttribute("src");
    cover.classList.remove("has-art");
    applyFallbackPalette(track);
  }

  function applyFallbackPalette(track) {
    const key = `${track.title}|${track.artist}`;
    const cached = colorCache.get(key);
    if (cached) {
      setAccent(cached.h, cached.s, cached.l);
      return;
    }
    let hash = 0;
    for (let i = 0; i < key.length; i += 1) hash = (hash * 31 + key.charCodeAt(i)) % 360;
    const hue = hash;
    colorCache.set(key, { h: hue, s: 42, l: 60 });
    setAccent(hue, 42, 60);
  }

  function extractAccent(img, cacheKey) {
    const cached = colorCache.get(cacheKey);
    if (cached) {
      setAccent(cached.h, cached.s, cached.l);
      return;
    }
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 24;
      canvas.height = 24;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, 24, 24);
      const { data } = ctx.getImageData(0, 0, 24, 24);
      let r = 0;
      let g = 0;
      let b = 0;
      let weight = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 3] < 40) continue;
        const max = Math.max(data[i], data[i + 1], data[i + 2]);
        const min = Math.min(data[i], data[i + 1], data[i + 2]);
        const sat = max === 0 ? 0 : (max - min) / max;
        // 越有颜色、越不极端的像素说话越算数——纯黑纯白会把主色冲淡
        const w = 0.25 + sat * 2.2 + (max > 30 && max < 240 ? 0.6 : 0);
        r += data[i] * w;
        g += data[i + 1] * w;
        b += data[i + 2] * w;
        weight += w;
      }
      if (!weight) throw new Error("empty");
      const hsl = rgbToHsl(r / weight, g / weight, b / weight);
      const tuned = { h: hsl.h, s: Math.min(78, Math.max(26, hsl.s * 1.15)), l: Math.min(70, Math.max(52, hsl.l)) };
      colorCache.set(cacheKey, tuned);
      setAccent(tuned.h, tuned.s, tuned.l);
    } catch (_) {
      applyFallbackPalette(state.current || { title: "♪", artist: "" });
    }
  }

  function rgbToHsl(r, g, b) {
    r /= 255;
    g /= 255;
    b /= 255;
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    const l = (max + min) / 2;
    let h = 0;
    let s = 0;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
      else if (max === g) h = ((b - r) / d + 2) / 6;
      else h = ((r - g) / d + 4) / 6;
    }
    return { h: Math.round(h * 360), s: Math.round(s * 100), l: Math.round(l * 100) };
  }

  function setAccent(h, s, l) {
    const root = document.documentElement.style;
    root.setProperty("--accent", `hsl(${h} ${s}% ${l}%)`);
    root.setProperty("--accent-2", `hsl(${h} ${Math.min(95, s + 12)}% ${Math.min(86, l + 14)}%)`);
    root.setProperty("--accent-soft", `hsl(${h} ${s}% ${l}% / 0.16)`);
  }

  function renderList() {
    const list = $("list");
    list.replaceChildren();
    if (state.tab === "playlists" && state.playlistId !== null) {
      list.append(playlistHeader());
    }
    const items = currentItems();
    if (!items.length) {
      list.append(emptyState());
      return;
    }
    const frag = document.createDocumentFragment();
    items.forEach((track, index) => frag.append(row(track, index)));
    list.append(frag);
  }

  function currentItems() {
    if (state.tab === "library") return filter(state.tracks);
    if (state.tab === "recent") return filter(state.recent);
    if (state.tab === "playlists") return state.playlistId !== null ? filter(state.playlistTracks) : [];
    return [];
  }

  function filter(items) {
    const q = state.query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((track) =>
      `${track.title} ${track.artist} ${track.album}`.toLowerCase().includes(q),
    );
  }

  function row(track, index) {
    const node = el("div", "row");
    node.setAttribute("role", "listitem");
    const active = state.current && sameTrack(state.current, track);
    if (active) {
      node.classList.add("active");
      if (state.playing) node.classList.add("playing");
    }
    node.append(el("span", "idx", String(index + 1)));

    const box = el("div");
    box.append(el("div", "title", track.title || "未命名"));
    const sub = [track.artist || "未知艺术家"];
    if (track.album) sub.push(track.album);
    box.append(el("div", "sub", sub.join(" · ")));
    node.append(box);

    node.append(el("span", "dur", fmtTime(track.duration)));

    const add = el("button", "add", "+");
    add.type = "button";
    add.title = "加入歌单";
    add.addEventListener("click", (event) => {
      event.stopPropagation();
      openPlaylistPicker(track);
    });
    node.append(add);

    node.addEventListener("click", () => {
      const queue = currentItems();
      setQueue(queue, state.tab);
      playAt(queue.indexOf(track));
    });
    return node;
  }

  function sameTrack(a, b) {
    if (!a || !b) return false;
    if (state.mode === "local") return a.key === b.key;
    return a.id === b.id;
  }

  function emptyState() {
    const wrap = el("div", "empty");
    if (state.query) {
      wrap.append(el("h2", null, "没有匹配的歌"));
      wrap.append(el("p", null, `试试更短的关键词，或者清空搜索。`));
      return wrap;
    }
    if (state.tab === "recent") {
      wrap.append(el("h2", null, "还没有播放记录"));
      wrap.append(el("p", null, "放一首歌，这里就会记下来。"));
      return wrap;
    }
    if (state.tab === "playlists" && state.playlistId !== null) {
      wrap.append(el("h2", null, "这个歌单还空着"));
      wrap.append(el("p", null, "在曲库里把鼠标移到歌上，点右侧的 + 加进来。"));
      return wrap;
    }
    if (state.tab === "playlists") {
      wrap.append(el("h2", null, "歌单是空的"));
      wrap.append(el("p", null, "用一个歌单把「跑步」「写代码」分开。"));
      const btn = el("button", "btn", "新建歌单");
      btn.type = "button";
      btn.addEventListener("click", createPlaylistFlow);
      wrap.append(btn);
      return wrap;
    }
    if (state.mode === "local") {
      wrap.append(el("h2", null, "离线预览模式"));
      wrap.append(el("p", null, "双击打开时没有后端，只能临时试听。选几首歌就能看到整套界面："));
      const btn = el("button", "btn", "选择音乐文件");
      btn.type = "button";
      btn.addEventListener("click", pickLocalFiles);
      wrap.append(btn);
      wrap.append(el("p", null, "接入 Butler 后（butler music），这里会变成整目录的曲库。"));
      return wrap;
    }
    wrap.append(el("h2", null, "曲库还是空的"));
    wrap.append(el("p", null, "把音乐放进下面这个目录，然后点「扫描」。不改名、不移动，只读索引："));
    const folder = (state.folders && state.folders[0]) || (state.status && state.status.default_folder) || "";
    if (folder) wrap.append(el("div", "path", folder));
    const scan = el("button", "btn", "开始扫描");
    scan.type = "button";
    scan.addEventListener("click", () => void scan());
    wrap.append(scan);
    const dir = el("button", "btn plain", "换个目录");
    dir.type = "button";
    dir.addEventListener("click", openFolders);
    wrap.append(dir);
    return wrap;
  }

  function playlistHeader() {
    const wrap = el("div", "row");
    wrap.style.gridTemplateColumns = "30px 1fr auto";
    const back = el("button", "add", "‹");
    back.type = "button";
    back.style.opacity = "1";
    back.addEventListener("click", (event) => {
      event.stopPropagation();
      state.playlistId = null;
      renderList();
    });
    wrap.append(back);
    const name = state.playlists.find((item) => item.id === state.playlistId);
    wrap.append(el("div", "title", name ? name.name : "歌单"));
    const play = el("button", "mini", "▶");
    play.type = "button";
    play.addEventListener("click", (event) => {
      event.stopPropagation();
      if (state.playlistTracks.length) {
        setQueue(state.playlistTracks, "playlists");
        playAt(0);
      }
    });
    wrap.append(play);
    return wrap;
  }

  /* ------------------------------------------------------------------ 歌单 */

  async function loadPlaylists() {
    if (state.mode === "local") {
      state.playlists = [];
      return;
    }
    const data = await api("/playlists");
    state.playlists = data.items || [];
  }

  async function createPlaylistFlow() {
    const name = window.prompt("歌单名字", "新歌单");
    if (!name) return;
    await api("/playlists", { method: "POST", body: JSON.stringify({ name }) });
    await loadPlaylists();
    await switchTab("playlists");
    toast(`已建「${name}」`);
  }

  function openPlaylistPicker(track) {
    if (state.mode === "local") {
      toast("离线模式不能存歌单，接入 Butler 后可用");
      return;
    }
    const sheet = modal();
    sheet.card.append(el("h3", null, "加入歌单"));
    sheet.card.append(el("p", "lead", `《${track.title}》`));
    if (!state.playlists.length) {
      const only = el("button", "btn", "先建一个歌单");
      only.type = "button";
      only.addEventListener("click", () => {
        sheet.close();
        void createPlaylistFlow();
      });
      sheet.card.append(only);
      return;
    }
    state.playlists.forEach((playlist) => {
      const item = el("div", "folder-item");
      item.append(el("span", null, `${playlist.name} · ${playlist.count} 首`));
      const add = el("button", null, "＋");
      add.type = "button";
      add.addEventListener("click", async () => {
        await api(`/playlists/${playlist.id}/tracks`, {
          method: "POST",
          body: JSON.stringify({ track_id: track.id }),
        });
        sheet.close();
        await loadPlaylists();
        if (state.playlistId === playlist.id) await openPlaylist(playlist.id);
        toast(`已加到「${playlist.name}」`);
      });
      item.append(add);
      sheet.card.append(item);
    });
  }

  async function openPlaylist(id) {
    state.playlistId = id;
    const data = await api(`/playlists/${id}/tracks`);
    state.playlistTracks = data.items || [];
    renderList();
  }

  /* ------------------------------------------------------------------ 歌词 */

  async function loadLyrics(track) {
    state.lyrics = [];
    state.lyricIndex = -1;
    $("lyrics-body").replaceChildren();
    if (state.mode === "local" || !track || !track.id) return;
    try {
      const data = await api(`/lyrics/${track.id}`);
      const parsed = parseLrc(data.lyrics || "");
      if (!parsed.length) {
        showLyricsPlaceholder("这首没有同名 .lrc。把歌词存成同名的 .lrc 放在歌曲旁边，再重新扫描。");
        return;
      }
      state.lyrics = parsed;
      renderLyrics();
    } catch (_) {
      showLyricsPlaceholder("读不到歌词。");
    }
  }

  function parseLrc(text) {
    const lines = [];
    let offset = 0;
    const offsetMatch = text.match(/\[offset:\s*(-?\d+)\]/i);
    if (offsetMatch) offset = Number(offsetMatch[1]) / 1000;
    text.split(/\r?\n/).forEach((raw) => {
      const stamps = [...raw.matchAll(/\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]/g)];
      if (!stamps.length) return;
      const content = raw.replace(/\[[^\]]*\]/g, "").trim();
      stamps.forEach((stamp) => {
        const ms = stamp[3] ? Number(stamp[3].padEnd(3, "0")) / 1000 : 0;
        lines.push({ t: Number(stamp[1]) * 60 + Number(stamp[2]) + ms + offset, text: content });
      });
    });
    return lines.filter((line) => line.t >= 0).sort((a, b) => a.t - b.t);
  }

  function renderLyrics() {
    const body = $("lyrics-body");
    body.replaceChildren();
    state.lyrics.forEach((line, index) => {
      const node = el("div", "lyric-line", line.text || "···");
      node.dataset.index = String(index);
      node.addEventListener("click", () => {
        audio.currentTime = line.t;
        if (audio.paused) void start();
      });
      body.append(node);
    });
  }

  function showLyricsPlaceholder(message) {
    const body = $("lyrics-body");
    body.replaceChildren(el("div", "lyrics-empty", message));
  }

  function syncLyrics(time) {
    if (!state.lyrics.length) return;
    let index = -1;
    for (let i = 0; i < state.lyrics.length; i += 1) {
      if (state.lyrics[i].t <= time + 0.15) index = i;
      else break;
    }
    if (index === state.lyricIndex) return;
    state.lyricIndex = index;
    const body = $("lyrics-body");
    [...body.children].forEach((node, i) => node.classList.toggle("on", i === index));
    const active = body.children[index];
    if (active && !$("lyrics").hidden) {
      active.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  /* ------------------------------------------------------------------ 频谱 */

  let audioCtx = null;
  let analyser = null;
  let rafId = 0;
  const canvas = $("spectrum");
  const cctx = canvas.getContext("2d");

  function initAudioGraph() {
    if (audioCtx) return;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      audioCtx = new AC();
      const source = audioCtx.createMediaElementSource(audio);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 128;
      analyser.smoothingTimeConstant = 0.78;
      source.connect(analyser);
      analyser.connect(audioCtx.destination);
    } catch (_) {
      analyser = null;
    }
  }

  function resizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.round(rect.width * dpr));
    canvas.height = Math.max(1, Math.round(rect.height * dpr));
    cctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function drawSpectrum() {
    const rect = canvas.getBoundingClientRect();
    const w = rect.width || 300;
    const h = rect.height || 46;
    cctx.clearRect(0, 0, w, h);
    const style = getComputedStyle(document.documentElement);
    const accent = style.getPropertyValue("--accent").trim() || "#c8a96a";
    const accent2 = style.getPropertyValue("--accent-2").trim() || accent;

    let values = null;
    if (analyser) {
      const data = new Uint8Array(analyser.frequencyBinCount);
      analyser.getByteFrequencyData(data);
      values = [];
      const usable = Math.floor(data.length * 0.72);
      let peak = 0;
      for (let i = 0; i < 42; i += 1) {
        const idx = Math.floor((i / 42) * usable);
        const value = data[idx] / 255;
        peak = Math.max(peak, value);
        values.push(value);
      }
      // 全是 0 说明还没真正出声（解码没开始 / 静音），别画一排 3px 的点当噪点
      if (peak < 0.02) values = null;
    }

    // 暂停且没有分析器：什么都不画，留白比一排装饰点安静
    if (!values && !state.playing) {
      return;
    }

    const bars = 42;
    const gap = 3;
    const barWidth = Math.max(2, (w - gap * (bars - 1)) / bars);
    const t = performance.now() / 1000;
    for (let i = 0; i < bars; i += 1) {
      // 播放中但拿不到分析器（某些 WebView 会拒绝 createMediaElementSource）：
      // 用时间的正弦假装频谱，至少让「在放」这件事有可见的反馈
      const fake = 0.3 + 0.22 * Math.sin(i * 0.6 + t * 3.1) + 0.12 * Math.sin(i * 1.9 - t * 1.7);
      if (values && values[i] < 0.03) continue; // 静音频段不画 3px 的点，否则像噪点
      const level = values ? values[i] : Math.max(0.05, fake);
      const barHeight = Math.max(3, level * h * 0.95);
      const x = i * (barWidth + gap);
      const y = h - barHeight;
      const grad = cctx.createLinearGradient(0, h, 0, y);
      grad.addColorStop(0, accent);
      grad.addColorStop(1, accent2);
      cctx.fillStyle = grad;
      cctx.globalAlpha = values ? 0.9 : 0.42;
      cctx.beginPath();
      const radius = barWidth / 2;
      cctx.roundRect(x, y, barWidth, barHeight, radius);
      cctx.fill();
    }
    cctx.globalAlpha = 1;
  }

  function loop() {
    drawSpectrum();
    if (state.playing) rafId = requestAnimationFrame(loop);
  }

  function startLoop() {
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(loop);
  }

  /* -------------------------------------------------------------- 播放状态 */

  audio.addEventListener("play", () => {
    state.playing = true;
    initAudioGraph();
    if (audioCtx && audioCtx.state === "suspended") void audioCtx.resume();
    paintNowPlaying();
    renderList();
    startLoop();
  });

  audio.addEventListener("pause", () => {
    state.playing = false;
    paintNowPlaying();
    renderList();
    drawSpectrum();
    cancelAnimationFrame(rafId);
  });

  audio.addEventListener("ended", onEnded);

  audio.addEventListener("loadedmetadata", () => {
    if (state.current && Number.isFinite(audio.duration)) {
      state.current.duration = audio.duration;
      $("t-all").textContent = fmtTime(audio.duration);
    }
  });

  audio.addEventListener("error", () => {
    if (!state.current) return;
    toast("这首播不了：系统可能不支持这个格式");
  });

  audio.addEventListener("timeupdate", () => {
    const duration = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : state.current?.duration || 0;
    const ratio = duration ? Math.min(1, audio.currentTime / duration) : 0;
    $("track-fill").style.width = `${ratio * 100}%`;
    $("t-cur").textContent = fmtTime(audio.currentTime);
    syncLyrics(audio.currentTime);
  });

  /* --------------------------------------------------------------- 进度拖动 */

  const trackBar = $("track");
  let dragging = false;

  function seekFromEvent(event) {
    const rect = trackBar.getBoundingClientRect();
    const x = Math.min(Math.max(event.clientX - rect.left, 0), rect.width);
    const ratio = rect.width ? x / rect.width : 0;
    const duration = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : state.current?.duration || 0;
    if (!duration) return;
    $("track-fill").style.width = `${ratio * 100}%`;
    $("t-cur").textContent = fmtTime(ratio * duration);
    audio.currentTime = ratio * duration;
  }

  trackBar.addEventListener("pointerdown", (event) => {
    if (!state.current) return;
    dragging = true;
    trackBar.classList.add("dragging");
    trackBar.setPointerCapture(event.pointerId);
    seekFromEvent(event);
  });

  trackBar.addEventListener("pointermove", (event) => {
    if (dragging) seekFromEvent(event);
  });

  trackBar.addEventListener("pointerup", (event) => {
    dragging = false;
    trackBar.classList.remove("dragging");
    try {
      trackBar.releasePointerCapture(event.pointerId);
    } catch (_) {
      /* 已经释放 */
    }
  });

  /* ------------------------------------------------------------------ 音量 */

  const VOL_KEY = "butler.music.volume";

  function setVolume(value) {
    const volume = Math.min(1, Math.max(0, value / 100));
    audio.volume = volume;
    $("vol").value = String(Math.round(volume * 100));
    $("btn-mute").classList.toggle("active", volume === 0);
    try {
      localStorage.setItem(VOL_KEY, String(volume));
    } catch (_) {
      /* 忽略 */
    }
  }

  $("vol").addEventListener("input", (event) => setVolume(Number(event.target.value)));
  $("btn-mute").addEventListener("click", () => setVolume(audio.volume > 0 ? 0 : 80));

  /* ------------------------------------------------------------------ 交互 */

  $("btn-play").addEventListener("click", toggle);
  $("btn-next").addEventListener("click", () => step(1));
  $("btn-prev").addEventListener("click", () => (audio.currentTime > 3 ? (audio.currentTime = 0) : step(-1)));

  $("btn-shuffle").addEventListener("click", () => {
    state.shuffle = !state.shuffle;
    $("btn-shuffle").classList.toggle("active", state.shuffle);
    toast(state.shuffle ? "随机播放：开" : "随机播放：关");
  });

  function paintRepeat() {
    const btn = $("btn-repeat");
    btn.classList.toggle("active", state.repeat !== "off");
    btn.textContent = state.repeat === "one" ? "⟳¹" : "⟳";
    btn.title =
      state.repeat === "off" ? "循环模式：关" : state.repeat === "all" ? "循环模式：列表" : "循环模式：单曲";
  }

  $("btn-repeat").addEventListener("click", () => {
    state.repeat = state.repeat === "off" ? "all" : state.repeat === "all" ? "one" : "off";
    paintRepeat();
    toast({ off: "列表播完就停", all: "列表循环", one: "单曲循环" }[state.repeat]);
  });

  $("btn-lyrics").addEventListener("click", () => {
    const panel = $("lyrics");
    panel.hidden = !panel.hidden;
    $("btn-lyrics").classList.toggle("active", !panel.hidden);
    if (!panel.hidden) syncLyrics(audio.currentTime);
  });
  $("lyrics-close").addEventListener("click", () => {
    $("lyrics").hidden = true;
    $("btn-lyrics").classList.remove("active");
  });

  $("q").addEventListener("input", (event) => {
    state.query = event.target.value;
    renderList();
  });

  $("tabs").addEventListener("click", (event) => {
    const tab = event.target.closest(".tab");
    if (!tab) return;
    void switchTab(tab.dataset.tab);
  });

  async function switchTab(tab) {
    state.tab = tab;
    state.playlistId = tab === "playlists" ? state.playlistId : null;
    [...document.querySelectorAll(".tab")].forEach((node) => node.classList.toggle("active", node.dataset.tab === tab));
    if (tab === "recent" && state.mode === "server") {
      try {
        const data = await api("/recent?limit=30");
        state.recent = data.items || [];
      } catch (error) {
        toast(`读不到播放记录：${error.message}`);
      }
    }
    if (tab === "playlists" && state.mode === "server") {
      try {
        await loadPlaylists();
        if (state.playlists.length === 1) await openPlaylist(state.playlists[0].id);
      } catch (error) {
        toast(`读不到歌单：${error.message}`);
      }
    }
    renderList();
  }

  window.addEventListener("resize", () => {
    resizeCanvas();
    drawSpectrum();
  });

  /* ---------------------------------------------------------------- 快捷键 */

  document.addEventListener("keydown", (event) => {
    const typing = ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName);
    if (event.key === "Escape" && typing) {
      document.activeElement.blur();
      return;
    }
    if (typing) return;
    switch (event.key) {
      case " ":
        event.preventDefault();
        toggle();
        break;
      case "ArrowRight":
        event.preventDefault();
        audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 5);
        break;
      case "ArrowLeft":
        event.preventDefault();
        audio.currentTime = Math.max(0, audio.currentTime - 5);
        break;
      case "ArrowUp":
        event.preventDefault();
        setVolume(audio.volume * 100 + 5);
        break;
      case "ArrowDown":
        event.preventDefault();
        setVolume(audio.volume * 100 - 5);
        break;
      case "n":
      case "N":
        step(1);
        break;
      case "p":
      case "P":
        step(-1);
        break;
      case "m":
      case "M":
        setVolume(audio.volume > 0 ? 0 : 80);
        break;
      case "l":
      case "L":
        $("btn-lyrics").click();
        break;
      case "f":
      case "F":
      case "/":
        event.preventDefault();
        $("q").focus();
        break;
      default:
        break;
    }
  });

  /* ------------------------------------------------------------- 目录/扫描 */

  function modal() {
    const layer = el("div", "sheet");
    const card = el("div", "sheet-card");
    layer.append(card);
    const close = () => layer.remove();
    layer.addEventListener("click", (event) => {
      if (event.target === layer) close();
    });
    document.body.append(layer);
    return { layer, card, close };
  }

  function openFolders() {
    const sheet = modal();
    sheet.card.append(el("h3", null, "音乐目录"));
    sheet.card.append(
      el("p", "lead", "只读：扫描只建索引，不改名、不移动、不写标签。可以加多个目录。"),
    );
    if (state.mode === "local") {
      sheet.card.append(
        el("p", "lead", "现在是离线预览模式，读不到目录。用 `butler music` 或面板第七屏打开就能扫整库。"),
      );
      const pick = el("button", "btn", "先选文件听听");
      pick.type = "button";
      pick.addEventListener("click", () => {
        sheet.close();
        pickLocalFiles();
      });
      sheet.card.append(pick);
      return;
    }
    const listBox = el("div");
    sheet.card.append(listBox);
    const paint = () => {
      listBox.replaceChildren();
      if (!state.folders.length) {
        listBox.append(el("p", "lead", "还没有目录。"));
        return;
      }
      state.folders.forEach((folder) => {
        const item = el("div", "folder-item");
        item.append(el("span", null, folder));
        const remove = el("button", null, "×");
        remove.type = "button";
        remove.title = "移除（不会删文件）";
        remove.addEventListener("click", async () => {
          const data = await api("/folders", {
            method: "POST",
            body: JSON.stringify({ action: "remove", path: folder }),
          });
          state.folders = data.folders || [];
          paint();
        });
        item.append(remove);
        listBox.append(item);
      });
    };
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
        const data = await api("/folders", { method: "POST", body: JSON.stringify({ path }) });
        state.folders = data.folders || [];
        input.value = "";
        paint();
        toast("目录已加入，点「扫描」开始建索引");
      } catch (error) {
        toast(error.message);
      }
    };
    add.addEventListener("click", () => void submit());
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") void submit();
    });
    form.append(input, add);
    sheet.card.append(form);

    const scanBtn = el("button", "btn", "扫描这些目录");
    scanBtn.type = "button";
    scanBtn.addEventListener("click", () => {
      sheet.close();
      void scan();
    });
    sheet.card.append(scanBtn);
  }

  async function scan() {
    if (state.mode === "local") {
      pickLocalFiles();
      return;
    }
    $("btn-scan").disabled = true;
    try {
      const data = await api("/scan", { method: "POST", body: JSON.stringify({ full: true }) });
      if (!data.started) {
        toast("已经在扫了，等这一轮结束");
        return;
      }
      toast("开始扫描，扫完会自己刷新");
      await pollScan();
    } catch (error) {
      toast(`扫描失败：${error.message}`);
    } finally {
      $("btn-scan").disabled = false;
    }
  }

  async function pollScan() {
    for (let i = 0; i < 600; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1200));
      const status = await api("/status");
      state.status = status.status;
      paintStatus();
      if (!status.status.scanning) {
        await loadLibrary();
        return;
      }
    }
  }

  /* --------------------------------------------------------- 离线：选文件 */

  function pickLocalFiles() {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.accept = "audio/*,.mp3,.flac,.m4a,.wav,.ogg,.opus";
    input.addEventListener("change", () => {
      const files = [...(input.files || [])];
      if (!files.length) return;
      files.forEach((file) => {
        const key = `${file.name}-${file.size}`;
        if (state.localFiles.has(key)) return;
        state.localFiles.set(key, file);
        const name = file.name.replace(/\.[^.]+$/, "");
        const [left, right] = name.split(/\s+-\s+/);
        state.localTracks.push({
          key,
          id: key,
          title: right || name,
          artist: right ? left : "本地文件",
          album: "",
          duration: 0,
          has_cover: false,
        });
      });
      state.tracks = state.localTracks;
      setQueue(filter(state.tracks), "library");
      if (!state.current && state.view.length) playAt(0);
      toast(`已载入 ${files.length} 首（离线试听）`);
    });
    input.click();
  }

  /* ------------------------------------------------------------ 系统媒体键 */

  function paintMediaSession(track) {
    if (!("mediaSession" in navigator)) return;
    try {
      const artwork = state.mode === "server" && track.has_cover ? [{ src: apiUrl(`/cover/${track.id}`), sizes: "512x512" }] : [];
      navigator.mediaSession.metadata = new window.MediaMetadata({
        title: track.title || "未命名",
        artist: track.artist || "未知艺术家",
        album: track.album || "",
        artwork,
      });
      navigator.mediaSession.setActionHandler("previoustrack", () => step(-1));
      navigator.mediaSession.setActionHandler("nexttrack", () => step(1));
      navigator.mediaSession.setActionHandler("play", () => void start());
      navigator.mediaSession.setActionHandler("pause", () => audio.pause());
    } catch (_) {
      /* 不支持就算了 */
    }
  }

  /* ------------------------------------------------------------------ 状态 */

  function paintStatus() {
    const bar = $("statusbar");
    const hint = "空格 播放 · ← → 快退快进 · L 歌词 · / 搜索";
    if (state.mode === "local") {
      bar.replaceChildren(el("span", null, "离线预览模式 · 文件不上传"), el("span", "hint", "选文件后可直接试听"));
      return;
    }
    if (!state.status) {
      bar.replaceChildren(el("span", null, "正在连接 Butler…"));
      return;
    }
    const status = state.status;
    const bits = [`曲库 ${status.tracks} 首`, `${status.folders.length} 个目录`];
    if (status.scanning) bits.push("扫描中…");
    else if (status.last_scan && status.last_scan.duration_ms !== undefined) {
      bits.push(`上次扫描 ${(status.last_scan.duration_ms / 1000).toFixed(1)}s`);
    }
    bar.replaceChildren(el("span", null, bits.join(" · ")), el("span", "hint", hint));
  }

  /* ------------------------------------------------------------ 快捷键弹层 */

  $("btn-keys").addEventListener("click", () => {
    const sheet = modal();
    sheet.card.append(el("h3", null, "快捷键"));
    sheet.card.append(el("p", "lead", "焦点不在搜索框时生效。"));
    const grid = el("div", "key-list");
    [
      ["空格", "播放 / 暂停"],
      ["← →", "后退 / 前进 5 秒"],
      ["↑ ↓", "音量"],
      ["N / P", "下一首 / 上一首"],
      ["M", "静音"],
      ["L", "歌词"],
      ["/ 或 F", "搜索"],
    ].forEach(([key, label]) => {
      const kbd = el("kbd", null, key);
      grid.append(kbd, el("span", null, label));
    });
    sheet.card.append(grid);
    const note = el("p", "lead");
    note.style.marginTop = "16px";
    note.textContent = "点歌词某一行可以直接跳到那一句。";
    sheet.card.append(note);
  });

  $("btn-folder").addEventListener("click", openFolders);
  $("btn-scan").addEventListener("click", () => void scan());

  /* ------------------------------------------------------------------ 启动 */

  async function loadLibrary() {
    if (state.mode === "local") {
      state.tracks = state.localTracks;
      setQueue(filter(state.tracks), "library");
      paintStatus();
      return;
    }
    const [tracks, status] = await Promise.all([api("/tracks?limit=2000"), api("/status")]);
    state.tracks = tracks.items || [];
    state.status = status.status;
    state.folders = state.status.folders || [];
    $("cnt-library").textContent = String(state.status.tracks ?? state.tracks.length);
    paintStatus();
    if (!state.current) {
      const header = $("now-title");
      header.textContent = state.tracks.length ? "选一首开始" : "曲库还是空的";
      $("now-meta").textContent = state.tracks.length
        ? `${state.tracks.length} 首在库 · 双击右侧任意一首`
        : "把音乐放进目录，点右上「扫描」";
      if (state.current === null) applyFallbackPalette({ title: "AURA", artist: "" });
    }
    setQueue(filter(currentItemsFor(state.tab)), state.tab);
  }

  function currentItemsFor(tab) {
    if (tab === "recent") return state.recent;
    if (tab === "playlists") return state.playlistTracks;
    return state.tracks;
  }

  function showTokenGate(message) {
    const sheet = modal();
    sheet.card.append(el("h3", null, "需要访问令牌"));
    sheet.card.append(el("p", "lead", message || "网关要求 Bearer token。可以在终端跑 `butler open`，里面那条链接自带令牌。"));
    const form = el("div", "folder-add");
    const input = el("input");
    input.type = "password";
    input.placeholder = "粘贴 data/api_token 里的令牌";
    const ok = el("button", "btn", "连接");
    ok.type = "button";
    const submit = async () => {
      state.token = input.value.trim();
      try {
        sessionStorage.setItem("butler.ui.token", state.token);
      } catch (_) {
        /* 忽略 */
      }
      sheet.close();
      await boot();
    };
    ok.addEventListener("click", () => void submit());
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") void submit();
    });
    form.append(input, ok);
    sheet.card.append(form);
  }

  async function boot() {
    adoptToken();
    resizeCanvas();
    drawSpectrum();
    paintRepeat();
    try {
      const stored = Number(localStorage.getItem(VOL_KEY));
      setVolume(Number.isFinite(stored) && stored > 0 ? stored * 100 : 80);
    } catch (_) {
      setVolume(80);
    }
    if (state.mode === "local") {
      $("brand-sub").textContent = "离线预览";
      $("btn-scan").textContent = "选文件";
      $("now-title").textContent = "还没选歌";
      $("now-meta").textContent = "点右上「选文件」，或拖几首进来试听";
      await loadLibrary();
      return;
    }
    try {
      await loadLibrary();
    } catch (error) {
      if (error.status === 401) {
        showTokenGate(`令牌不对或没带：${error.message}`);
        return;
      }
      if (error.status === 503) {
        showTokenGate("网关还没配置令牌（data/api_token 不存在）。先跑一次 `butler open` 生成。");
        return;
      }
      $("statusbar").replaceChildren(el("span", null, `连不上网关：${error.message}`));
      $("now-title").textContent = "连不上 Butler";
      $("now-meta").textContent = "确认 `butler tui` 正在运行，再刷新";
    }
  }

  /* ------------------------------------------------- 桌面壳 / 自动化入口 */

  // 桌面壳（pywebview）与调试脚本通过这个对象控制播放，不需要模拟点击
  window.__aura = {
    toggle,
    next: () => step(1),
    prev: () => step(-1),
    seek: (seconds) => {
      if (Number.isFinite(seconds)) audio.currentTime = seconds;
    },
    state: () => ({
      mode: state.mode,
      playing: state.playing,
      track: state.current ? state.current.title : null,
      count: state.tracks.length,
    }),
  };

  void boot();
})();
