(() => {
  // apps/music-player/src/accent.ts
  function rgbToHsl(r, g, b) {
    const rn = r / 255;
    const gn = g / 255;
    const bn = b / 255;
    const max = Math.max(rn, gn, bn);
    const min = Math.min(rn, gn, bn);
    const l = (max + min) / 2;
    let h = 0;
    let s = 0;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === rn)
        h = ((gn - bn) / d + (gn < bn ? 6 : 0)) / 6;
      else if (max === gn)
        h = ((bn - rn) / d + 2) / 6;
      else
        h = ((rn - gn) / d + 4) / 6;
    }
    return { h: Math.round(h * 360), s: Math.round(s * 100), l: Math.round(l * 100) };
  }

  class CoverArt {
    img;
    cover;
    initial;
    cache = new Map;
    seq = 0;
    constructor(img, cover, initial) {
      this.img = img;
      this.cover = cover;
      this.initial = initial;
      this.img.crossOrigin = "anonymous";
    }
    render(src, key, seed) {
      const ticket = ++this.seq;
      const letter = (seed.title || "♪").trim().charAt(0).toUpperCase();
      this.initial.textContent = letter || "♪";
      if (!src) {
        this.img.hidden = true;
        this.img.removeAttribute("src");
        this.cover.classList.remove("has-art");
        this.fallback(seed);
        return;
      }
      const cacheKey = String(key);
      const cached = this.cache.get(cacheKey);
      if (this.img.getAttribute("src") === src && this.img.complete && this.img.naturalWidth > 0) {
        this.img.hidden = false;
        this.cover.classList.add("has-art");
        if (cached)
          this.apply(cached);
        else
          this.extract(this.img, cacheKey);
        return;
      }
      this.img.hidden = true;
      this.img.alt = seed.title ? `${seed.title} 封面` : "封面";
      this.img.onload = () => {
        if (ticket !== this.seq)
          return;
        this.img.hidden = false;
        this.cover.classList.add("has-art");
        this.extract(this.img, cacheKey);
      };
      this.img.onerror = () => {
        if (ticket !== this.seq)
          return;
        this.img.hidden = true;
        this.cover.classList.remove("has-art");
        this.fallback(seed);
      };
      this.img.src = src;
    }
    apply(palette) {
      const root = document.documentElement.style;
      const { h, s, l } = palette;
      root.setProperty("--accent", `hsl(${h} ${s}% ${l}%)`);
      root.setProperty("--accent-2", `hsl(${h} ${Math.min(95, s + 12)}% ${Math.min(86, l + 14)}%)`);
      root.setProperty("--accent-soft", `hsl(${h} ${s}% ${l}% / 0.16)`);
    }
    fallback(seed) {
      const key = `${seed.title}|${seed.artist}`;
      const cached = this.cache.get(key);
      if (cached) {
        this.apply(cached);
        return;
      }
      let hash = 0;
      for (let i = 0;i < key.length; i += 1)
        hash = (hash * 31 + key.charCodeAt(i)) % 360;
      const palette = { h: hash, s: 42, l: 60 };
      this.cache.set(key, palette);
      this.apply(palette);
    }
    extract(img, cacheKey) {
      try {
        const canvas = document.createElement("canvas");
        canvas.width = 24;
        canvas.height = 24;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (!ctx)
          throw new Error("no canvas");
        ctx.drawImage(img, 0, 0, 24, 24);
        const { data } = ctx.getImageData(0, 0, 24, 24);
        let r = 0;
        let g = 0;
        let b = 0;
        let weight = 0;
        for (let i = 0;i < data.length; i += 4) {
          if (data[i + 3] < 40)
            continue;
          const max = Math.max(data[i], data[i + 1], data[i + 2]);
          const min = Math.min(data[i], data[i + 1], data[i + 2]);
          const sat = max === 0 ? 0 : (max - min) / max;
          const w = 0.25 + sat * 2.2 + (max > 30 && max < 240 ? 0.6 : 0);
          r += data[i] * w;
          g += data[i + 1] * w;
          b += data[i + 2] * w;
          weight += w;
        }
        if (!weight)
          throw new Error("empty");
        const base = rgbToHsl(r / weight, g / weight, b / weight);
        const tuned = {
          h: base.h,
          s: Math.min(78, Math.max(26, base.s * 1.15)),
          l: Math.min(70, Math.max(52, base.l))
        };
        this.cache.set(cacheKey, tuned);
        this.apply(tuned);
      } catch {
        this.fallback({ title: "♪", artist: cacheKey });
      }
    }
  }

  // apps/music-player/src/format.ts
  function fmtTime(seconds) {
    if (seconds === null || seconds === undefined)
      return "0:00";
    if (!Number.isFinite(seconds) || seconds < 0)
      return "0:00";
    const total = Math.round(seconds);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }
  function parseLrc(text) {
    if (!text)
      return [];
    const lines = [];
    const offsetMatch = text.match(/\[offset:\s*(-?\d+)\]/i);
    const offset = offsetMatch ? Number(offsetMatch[1]) / 1000 : 0;
    for (const raw of text.split(/\r?\n/)) {
      const stamps = [...raw.matchAll(/\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]/g)];
      if (!stamps.length)
        continue;
      const content = raw.replace(/\[[^\]]*\]/g, "").trim();
      for (const stamp of stamps) {
        const fraction = stamp[3] ? Number(stamp[3].padEnd(3, "0")) / 1000 : 0;
        lines.push({
          t: Number(stamp[1]) * 60 + Number(stamp[2]) + fraction + offset,
          text: content
        });
      }
    }
    return lines.filter((line) => line.t >= 0).sort((a, b) => a.t - b.t);
  }
  function lyricIndexAt(lines, time, lead = 0.15) {
    let index = -1;
    for (let i = 0;i < lines.length; i += 1) {
      if (lines[i].t <= time + lead)
        index = i;
      else
        break;
    }
    return index;
  }
  function matchesQuery(track, query) {
    const q = query.trim().toLowerCase();
    if (!q)
      return true;
    const haystack = `${track.title} ${track.artist} ${track.album}`.toLowerCase();
    return haystack.includes(q);
  }
  function filterTracks(tracks, query) {
    const q = query.trim();
    if (!q)
      return tracks;
    return tracks.filter((track) => matchesQuery(track, q));
  }
  function nextRepeat(mode) {
    if (mode === "off")
      return "all";
    if (mode === "all")
      return "one";
    return "off";
  }
  var REPEAT_LABEL = {
    off: "列表播完就停",
    all: "列表循环",
    one: "单曲循环"
  };
  var REPEAT_TITLE = {
    off: "循环模式：关",
    all: "循环模式：列表",
    one: "循环模式：单曲"
  };

  // apps/music-player/src/state.ts
  var MODE = location.protocol === "file:" ? "local" : "server";
  var state = {
    mode: MODE,
    token: "",
    base: "",
    library: [],
    recent: [],
    playlists: [],
    playlistId: null,
    playlistTracks: [],
    status: null,
    folders: [],
    tab: "library",
    query: "",
    localFiles: new Map,
    localTracks: [],
    online: false
  };
  function currentItems() {
    if (state.tab === "library")
      return filterTracks(state.library, state.query);
    if (state.tab === "recent")
      return filterTracks(state.recent, state.query);
    if (state.tab === "playlists") {
      return state.playlistId === null ? [] : filterTracks(state.playlistTracks, state.query);
    }
    return [];
  }

  // apps/music-player/src/api.ts
  class ApiError extends Error {
    status;
    constructor(message, status) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }
  function apiUrl(path) {
    const sep = path.includes("?") ? "&" : "?";
    return `${state.base}/api/music${path}${sep}token=${encodeURIComponent(state.token)}`;
  }
  async function request(path, init = {}) {
    const res = await fetch(apiUrl(path), {
      ...init,
      headers: { "Content-Type": "application/json", ...init.headers ?? {} }
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch {}
      throw new ApiError(detail, res.status);
    }
    return await res.json();
  }
  function post(path, payload) {
    return request(path, {
      method: "POST",
      body: JSON.stringify(payload ?? {})
    });
  }
  var api = {
    status: () => request("/status"),
    tracks: (limit = 2000) => request(`/tracks?limit=${limit}`),
    recent: (limit = 30) => request(`/recent?limit=${limit}`),
    recordPlay: (trackId) => post("/play", { track_id: trackId }),
    lyrics: (trackId) => request(`/lyrics/${trackId}`),
    playlists: () => request("/playlists"),
    createPlaylist: (name) => post("/playlists", { name }),
    playlistTracks: (playlistId) => request(`/playlists/${playlistId}/tracks`),
    addToPlaylist: (playlistId, trackId) => post(`/playlists/${playlistId}/tracks`, { track_id: trackId }),
    scan: (full = true) => post("/scan", { full }),
    addFolder: (path) => post("/folders", { path }),
    removeFolder: (path) => post("/folders", { action: "remove", path })
  };

  // apps/music-player/src/dom.ts
  function $(id) {
    const node = document.getElementById(id);
    if (!node)
      throw new Error(`页面缺少节点 #${id}`);
    return node;
  }
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className)
      node.className = className;
    if (text !== undefined)
      node.textContent = text;
    return node;
  }
  var toastTimer = 0;
  function toast(message) {
    const node = $("toast");
    node.textContent = message;
    node.hidden = false;
    requestAnimationFrame(() => node.classList.add("show"));
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      node.classList.remove("show");
      window.setTimeout(() => {
        node.hidden = true;
      }, 220);
    }, 2200);
  }
  function sheet() {
    const layer = el("div", "sheet");
    const card = el("div", "sheet-card");
    layer.append(card);
    const close = () => layer.remove();
    layer.addEventListener("click", (event) => {
      if (event.target === layer)
        close();
    });
    document.body.append(layer);
    return { layer, card, close };
  }

  // apps/music-player/src/deck.ts
  class Deck {
    player;
    art;
    deps;
    root;
    title = $("now-title");
    meta = $("now-meta");
    current = $("t-cur");
    total = $("t-all");
    track = $("track");
    fill = $("track-fill");
    playBtn = $("btn-play");
    repeatBtn = $("btn-repeat");
    shuffleBtn = $("btn-shuffle");
    muteBtn = $("btn-mute");
    volume = $("vol");
    dragging = false;
    constructor(player, art, deps) {
      this.player = player;
      this.art = art;
      this.deps = deps;
      const root = document.querySelector(".deck");
      if (!root)
        throw new Error("页面缺少 .deck");
      this.root = root;
      this.playBtn.addEventListener("click", () => this.player.toggle());
      $("btn-next").addEventListener("click", () => this.player.next());
      $("btn-prev").addEventListener("click", () => this.player.prev());
      this.shuffleBtn.addEventListener("click", () => this.player.toggleShuffle());
      this.repeatBtn.addEventListener("click", () => this.player.cycleRepeat());
      this.muteBtn.addEventListener("click", () => this.player.toggleMute());
      this.volume.addEventListener("input", () => {
        this.player.setVolume(Number(this.volume.value));
      });
      this.track.addEventListener("pointerdown", (event) => {
        if (!this.player.current)
          return;
        this.dragging = true;
        this.track.classList.add("dragging");
        this.track.setPointerCapture(event.pointerId);
        this.seekFrom(event);
      });
      this.track.addEventListener("pointermove", (event) => {
        if (this.dragging)
          this.seekFrom(event);
      });
      const stop = (event) => {
        this.dragging = false;
        this.track.classList.remove("dragging");
        try {
          this.track.releasePointerCapture(event.pointerId);
        } catch {}
      };
      this.track.addEventListener("pointerup", stop);
      this.track.addEventListener("pointercancel", stop);
    }
    seekFrom(event) {
      const rect = this.track.getBoundingClientRect();
      const x = Math.min(Math.max(event.clientX - rect.left, 0), rect.width);
      this.player.seekRatio(rect.width ? x / rect.width : 0);
      this.paintTime();
    }
    paintTrack() {
      const track = this.player.current;
      if (!track)
        return;
      this.title.textContent = track.title || "未命名";
      const parts = [track.artist || "未知艺术家"];
      if (track.album)
        parts.push(`《${track.album}》`);
      if (track.year)
        parts.push(String(track.year));
      this.meta.textContent = parts.join(" · ");
      this.total.textContent = fmtTime(track.duration);
      this.art.render(this.deps.coverUrl(track), track.id, track);
    }
    paintIdle(title, meta) {
      this.title.textContent = title;
      this.meta.textContent = meta;
      this.total.textContent = "0:00";
    }
    paintPlaying() {
      const playing = this.player.playing && !!this.player.current;
      this.root.classList.toggle("playing", playing);
      this.playBtn.textContent = playing ? "❚❚" : "▶";
      this.playBtn.classList.toggle("playing", playing);
      this.playBtn.title = playing ? "暂停" : "播放";
    }
    paintTime() {
      const duration = this.player.duration;
      const ratio = duration ? Math.min(1, this.player.currentTime / duration) : 0;
      this.fill.style.width = `${ratio * 100}%`;
      this.current.textContent = fmtTime(this.player.currentTime);
      if (duration)
        this.total.textContent = fmtTime(duration);
    }
    paintVolume() {
      const percent = this.player.volumePercent;
      this.volume.value = String(percent);
      this.muteBtn.classList.toggle("active", percent === 0);
    }
    paintMode() {
      this.shuffleBtn.classList.toggle("active", this.player.shuffle);
      this.shuffleBtn.title = this.player.shuffle ? "随机播放：开" : "随机播放：关";
      const mode = this.player.repeat;
      this.repeatBtn.classList.toggle("active", mode !== "off");
      this.repeatBtn.textContent = mode === "one" ? "⟳¹" : "⟳";
      this.repeatBtn.title = REPEAT_TITLE[mode];
    }
  }

  // apps/music-player/src/list.ts
  function sameTrack(a, b) {
    if (a.key || b.key)
      return (a.key ?? a.id) === (b.key ?? b.id);
    return a.id === b.id;
  }
  function renderList(ctx) {
    const list = $("list");
    list.replaceChildren();
    if (state.tab === "playlists" && state.playlistId !== null) {
      list.append(playlistHeader(ctx));
    }
    const items = currentItems();
    if (!items.length) {
      list.append(emptyState(ctx));
      return;
    }
    const frag = document.createDocumentFragment();
    items.forEach((track, index) => frag.append(row(ctx, track, index)));
    list.append(frag);
  }
  function paintActiveRow(player) {
    const active = document.querySelector("#list .row.active");
    if (!active)
      return;
    active.classList.toggle("playing", player.playing && !!player.current);
  }
  function row(ctx, track, index) {
    const { player } = ctx;
    const node = el("div", "row");
    node.setAttribute("role", "listitem");
    if (player.current && sameTrack(player.current, track)) {
      node.classList.add("active");
      if (player.playing)
        node.classList.add("playing");
    }
    node.append(el("span", "idx", String(index + 1)));
    const box = el("div");
    box.append(el("div", "title", track.title || "未命名"));
    const sub = [track.artist || "未知艺术家"];
    if (track.album)
      sub.push(track.album);
    box.append(el("div", "sub", sub.join(" · ")));
    // 加密文件不是「格式不支持」：不用去装解码器，得回平台重新导出。
    // 所以单独标出来并拦住播放，否则用户会以为播放器坏了。
    if (track.status === "protected") {
      node.classList.add("blocked");
      box.append(el("span", "tag warn", "加密文件"));
    } else if (track.status === "unknown") {
      // 后缀写着 .flac、内容却是密文：这类改名文件最坑，单独标出来
      node.classList.add("blocked");
      box.append(el("span", "tag warn", "疑似改名"));
    } else if (track.status === "transcode") {
      box.append(el("span", "tag", "需转码"));
    }
    node.append(box);
    node.append(el("span", "dur", fmtTime(track.duration)));
    const add = el("button", "add", "+");
    add.type = "button";
    add.title = "加入歌单";
    add.addEventListener("click", (event) => {
      event.stopPropagation();
      ctx.actions.addToPlaylist(track);
    });
    node.append(add);
    node.addEventListener("click", () => {
      if (track.status === "protected") {
        toast("这是平台的加密文件（ncm / qmc / kgm），要在客户端里导出成 mp3 或 flac 才能播");
        return;
      }
      if (track.status === "unknown") {
        toast("这个文件只是名字像 flac，里面不是音频头——多半是加密文件改了后缀，回客户端导出即可");
        return;
      }
      const queue = currentItems();
      const at = queue.indexOf(track);
      ctx.actions.play(queue, state.tab, at >= 0 ? at : index);
    });
    return node;
  }
  function playlistHeader(ctx) {
    const wrap = el("div", "row");
    wrap.style.gridTemplateColumns = "30px 1fr auto";
    const back = el("button", "add", "‹");
    back.type = "button";
    back.style.opacity = "1";
    back.title = "返回歌单列表";
    back.addEventListener("click", (event) => {
      event.stopPropagation();
      ctx.actions.backToPlaylists();
    });
    wrap.append(back);
    const found = state.playlists.find((item) => item.id === state.playlistId);
    wrap.append(el("div", "title", found ? found.name : "歌单"));
    const play = el("button", "mini", "▶");
    play.type = "button";
    play.title = "播放整个歌单";
    play.addEventListener("click", (event) => {
      event.stopPropagation();
      const items = currentItems();
      if (items.length)
        ctx.actions.play(items, "playlists", 0);
    });
    wrap.append(play);
    return wrap;
  }
  function emptyState(ctx) {
    const wrap = el("div", "empty");
    if (state.query) {
      wrap.append(el("h2", null, "没有匹配的歌"));
      wrap.append(el("p", null, "试试更短的关键词，或者清空搜索。"));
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
      btn.addEventListener("click", () => ctx.actions.createPlaylist());
      wrap.append(btn);
      return wrap;
    }
    if (state.mode === "local") {
      wrap.append(el("h2", null, "离线预览模式"));
      wrap.append(el("p", null, "双击打开时没有后端，只能临时试听。选几首歌就能看到整套界面："));
      const btn = el("button", "btn", "选择音乐文件");
      btn.type = "button";
      btn.addEventListener("click", () => ctx.actions.pickLocalFiles());
      wrap.append(btn);
      const link = el("button", "btn plain", "连接 Butler 曲库");
      link.type = "button";
      link.addEventListener("click", () => ctx.actions.connect());
      wrap.append(link);
      wrap.append(el("p", null, "接上正在跑的 Butler，这里就是家里那整份曲库，不用重新索引。"));
      return wrap;
    }
    wrap.append(el("h2", null, "曲库还是空的"));
    wrap.append(el("p", null, "把音乐放进下面这个目录，然后点「扫描」。不改名、不移动，只读索引："));
    const folder = state.status?.folders[0] ?? state.status?.default_folder ?? "";
    if (folder)
      wrap.append(el("div", "path", folder));
    const scan = el("button", "btn", "开始扫描");
    scan.type = "button";
    scan.addEventListener("click", () => ctx.actions.startScan());
    wrap.append(scan);
    const dir = el("button", "btn plain", "换个目录");
    dir.type = "button";
    dir.addEventListener("click", () => ctx.actions.openFolders());
    wrap.append(dir);
    return wrap;
  }

  // apps/music-player/src/lyrics.ts
  class LyricsView {
    panel;
    body;
    toggleBtn;
    closeBtn;
    player;
    lines = [];
    index = -1;
    constructor(panel, body, toggleBtn, closeBtn, player) {
      this.panel = panel;
      this.body = body;
      this.toggleBtn = toggleBtn;
      this.closeBtn = closeBtn;
      this.player = player;
      this.toggleBtn.addEventListener("click", () => this.toggle());
      this.closeBtn.addEventListener("click", () => this.hide());
    }
    get visible() {
      return !this.panel.hidden;
    }
    toggle() {
      if (this.visible)
        this.hide();
      else
        this.show();
    }
    show() {
      this.panel.hidden = false;
      this.toggleBtn.classList.add("active");
      this.sync(this.player.currentTime, true);
    }
    hide() {
      this.panel.hidden = true;
      this.toggleBtn.classList.remove("active");
    }
    async load(track) {
      this.lines = [];
      this.index = -1;
      this.body.replaceChildren();
      if (state.mode === "local" || !track || typeof track.id !== "number")
        return;
      try {
        const data = await api.lyrics(track.id);
        const parsed = parseLrc(data.lyrics || "");
        if (!parsed.length) {
          this.placeholder("这首没有同名 .lrc。把歌词存成同名的 .lrc 放在歌曲旁边，再重新扫描。");
          return;
        }
        this.lines = parsed;
        this.render();
        if (this.visible)
          this.sync(this.player.currentTime, true);
      } catch {
        this.placeholder("读不到歌词。");
      }
    }
    sync(time, force = false) {
      if (!this.lines.length)
        return;
      const index = lyricIndexAt(this.lines, time);
      if (index === this.index && !force)
        return;
      this.index = index;
      [...this.body.children].forEach((node, i) => node.classList.toggle("on", i === index));
      const active = this.body.children[index];
      if (active && this.visible)
        active.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    render() {
      this.body.replaceChildren();
      this.lines.forEach((line, index) => {
        const node = el("div", "lyric-line", line.text || "···");
        node.dataset.index = String(index);
        node.addEventListener("click", () => {
          this.player.seek(line.t);
          if (this.player.audio.paused)
            this.player.start();
        });
        this.body.append(node);
      });
    }
    placeholder(message) {
      this.body.replaceChildren(el("div", "lyrics-empty", message));
    }
  }

  // apps/music-player/src/player.ts
  var VOLUME_KEY = "butler.music.volume";

  class Player {
    audio;
    deps;
    queue = [];
    queueKind = "library";
    index = -1;
    current = null;
    playing = false;
    shuffle = false;
    repeat = "off";
    listeners = new Map;
    objectUrl = null;
    constructor(audio, deps) {
      this.audio = audio;
      this.deps = deps;
      audio.addEventListener("play", () => {
        this.playing = true;
        this.emit("playing");
      });
      audio.addEventListener("pause", () => {
        this.playing = false;
        this.emit("playing");
      });
      audio.addEventListener("ended", () => this.onEnded());
      audio.addEventListener("timeupdate", () => this.emit("time"));
      audio.addEventListener("loadedmetadata", () => {
        if (this.current && Number.isFinite(audio.duration)) {
          this.current.duration = audio.duration;
        }
        this.emit("time");
      });
      audio.addEventListener("error", () => {
        if (!this.current)
          return;
        toast("这首播不了：系统可能不支持这个格式");
      });
      this.restoreVolume();
    }
    on(event, handler) {
      let set = this.listeners.get(event);
      if (!set) {
        set = new Set;
        this.listeners.set(event, set);
      }
      set.add(handler);
    }
    emit(event) {
      const set = this.listeners.get(event);
      if (!set)
        return;
      for (const handler of set)
        handler();
    }
    setQueue(items, kind) {
      this.queue = items.slice();
      this.queueKind = kind;
      this.emit("queue");
    }
    playAt(index) {
      const track = this.queue[index];
      if (!track)
        return;
      this.index = index;
      this.current = track;
      const src = this.deps.resolveSrc(track);
      this.emit("track");
      this.emit("time");
      if (!src) {
        toast("文件已不在，请重新选择");
        return;
      }
      if (this.objectUrl && this.objectUrl !== src) {
        URL.revokeObjectURL(this.objectUrl);
        this.objectUrl = null;
      }
      if (src.startsWith("blob:"))
        this.objectUrl = src;
      this.audio.src = src;
      this.deps.recordPlay(track);
      this.deps.loadLyrics(track);
      this.start();
    }
    async start() {
      try {
        await this.audio.play();
      } catch (error) {
        const name = error?.name;
        if (name === "NotAllowedError")
          toast("浏览器拦了自动播放，点一下播放键");
        else
          toast(`播不了：${error.message || "格式可能不被支持"}`);
      }
    }
    toggle() {
      if (!this.current) {
        if (this.queue.length)
          this.playAt(0);
        return;
      }
      if (this.audio.paused)
        this.start();
      else
        this.audio.pause();
    }
    onEnded() {
      if (this.repeat === "one") {
        this.audio.currentTime = 0;
        this.start();
        return;
      }
      if (this.repeat === "off" && !this.shuffle && this.index === this.queue.length - 1) {
        this.audio.pause();
        return;
      }
      this.step(1);
    }
    step(delta) {
      if (!this.queue.length)
        return;
      let next;
      if (this.shuffle) {
        if (this.queue.length === 1)
          next = 0;
        else {
          do {
            next = Math.floor(Math.random() * this.queue.length);
          } while (next === this.index);
        }
      } else {
        next = this.index + delta;
        if (next < 0)
          next = this.queue.length - 1;
        if (next >= this.queue.length)
          next = 0;
      }
      this.playAt(next);
    }
    next() {
      this.step(1);
    }
    prev() {
      if (this.audio.currentTime > 3)
        this.audio.currentTime = 0;
      else
        this.step(-1);
    }
    get duration() {
      if (Number.isFinite(this.audio.duration) && this.audio.duration > 0)
        return this.audio.duration;
      return this.current?.duration ?? 0;
    }
    get currentTime() {
      return this.audio.currentTime || 0;
    }
    seek(seconds) {
      if (!Number.isFinite(seconds))
        return;
      const limit = this.duration;
      this.audio.currentTime = Math.max(0, limit ? Math.min(seconds, limit) : seconds);
      this.emit("time");
    }
    seekRatio(ratio) {
      const duration = this.duration;
      if (!duration)
        return;
      this.seek(Math.min(1, Math.max(0, ratio)) * duration);
    }
    setVolume(percent, persist = true) {
      const value = Math.min(1, Math.max(0, percent / 100));
      this.audio.volume = value;
      if (persist) {
        try {
          localStorage.setItem(VOLUME_KEY, String(value));
        } catch {}
      }
      this.emit("volume");
    }
    get volumePercent() {
      return Math.round(this.audio.volume * 100);
    }
    toggleMute() {
      this.setVolume(this.audio.volume > 0 ? 0 : 80);
    }
    restoreVolume() {
      try {
        const stored = Number(localStorage.getItem(VOLUME_KEY));
        this.setVolume(Number.isFinite(stored) && stored > 0 ? stored * 100 : 80, false);
      } catch {
        this.setVolume(80, false);
      }
    }
    toggleShuffle() {
      this.shuffle = !this.shuffle;
      this.emit("mode");
      toast(this.shuffle ? "随机播放：开" : "随机播放：关");
    }
    cycleRepeat() {
      this.repeat = nextRepeat(this.repeat);
      this.emit("mode");
      toast(REPEAT_LABEL[this.repeat]);
    }
  }

  // apps/music-player/src/spectrum.ts
  var BARS = 42;
  var GAP = 3;

  class Spectrum {
    canvas;
    audio;
    ctx;
    analyser = null;
    audioCtx = null;
    graphTried = false;
    playing = false;
    frame = 0;
    constructor(canvas, audio) {
      this.canvas = canvas;
      this.audio = audio;
      const ctx = canvas.getContext("2d");
      if (!ctx)
        throw new Error("这台机器没有 canvas 2d");
      this.ctx = ctx;
      this.resize();
    }
    initGraph() {
      if (this.graphTried)
        return;
      this.graphTried = true;
      try {
        const Ctor = window.AudioContext ?? window.webkitAudioContext;
        if (!Ctor)
          return;
        const ctx = new Ctor;
        const source = ctx.createMediaElementSource(this.audio);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 128;
        analyser.smoothingTimeConstant = 0.78;
        source.connect(analyser);
        analyser.connect(ctx.destination);
        this.audioCtx = ctx;
        this.analyser = analyser;
      } catch {
        this.analyser = null;
      }
    }
    setPlaying(playing) {
      this.playing = playing;
      if (playing) {
        this.initGraph();
        if (this.audioCtx && this.audioCtx.state === "suspended")
          this.audioCtx.resume();
        this.start();
      } else {
        cancelAnimationFrame(this.frame);
        this.draw();
      }
    }
    resize() {
      const rect = this.canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.canvas.width = Math.max(1, Math.round(rect.width * dpr));
      this.canvas.height = Math.max(1, Math.round(rect.height * dpr));
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    start() {
      cancelAnimationFrame(this.frame);
      const loop = () => {
        this.draw();
        if (this.playing)
          this.frame = requestAnimationFrame(loop);
      };
      this.frame = requestAnimationFrame(loop);
    }
    draw() {
      const rect = this.canvas.getBoundingClientRect();
      const w = rect.width || 300;
      const h = rect.height || 52;
      const { ctx } = this;
      ctx.clearRect(0, 0, w, h);
      const style = getComputedStyle(document.documentElement);
      const accent = style.getPropertyValue("--accent").trim() || "#c8a96a";
      const accent2 = style.getPropertyValue("--accent-2").trim() || accent;
      let values = null;
      let peak = 0;
      if (this.analyser) {
        const data = new Uint8Array(this.analyser.frequencyBinCount);
        this.analyser.getByteFrequencyData(data);
        const usable = Math.floor(data.length * 0.72);
        const collected = [];
        for (let i = 0;i < BARS; i += 1) {
          const index = Math.floor(i / BARS * usable);
          const value = data[index] / 255;
          peak = Math.max(peak, value);
          collected.push(value);
        }
        values = collected;
      }
      const coverage = values ? values.filter((v) => v >= 0.04).length : 0;
      const useReal = values !== null && peak >= 0.08 && coverage >= BARS * 0.4;
      if (!useReal && !this.playing)
        return;
      const barWidth = Math.max(2, (w - GAP * (BARS - 1)) / BARS);
      const now = performance.now() / 1000;
      for (let i = 0;i < BARS; i += 1) {
        const fake = 0.3 + 0.22 * Math.sin(i * 0.6 + now * 3.1) + 0.12 * Math.sin(i * 1.9 - now * 1.7);
        const real = useReal && values ? values[i] ?? 0 : 0;
        if (useReal && real < 0.03)
          continue;
        const level = useReal ? real : Math.max(0.05, fake);
        const barHeight = Math.max(3, level * h * 0.95);
        const x = i * (barWidth + GAP);
        const y = h - barHeight;
        const gradient = ctx.createLinearGradient(0, h, 0, y);
        gradient.addColorStop(0, accent);
        gradient.addColorStop(1, accent2);
        ctx.fillStyle = gradient;
        ctx.globalAlpha = useReal ? 0.9 : 0.42;
        ctx.beginPath();
        ctx.roundRect(x, y, barWidth, barHeight, barWidth / 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
  }

  // apps/music-player/src/main.ts
  var TOKEN_KEY = "butler.ui.token";
  var BASE_KEY = "butler.ui.base";
  function adoptToken() {
    const raw = location.hash.replace(/^#/, "");
    if (raw) {
      const params = new URLSearchParams(raw);
      const fromHash = params.get("t") ?? params.get("token");
      if (fromHash) {
        state.token = fromHash;
        try {
          sessionStorage.setItem(TOKEN_KEY, fromHash);
        } catch {}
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
        state.token = window.parent.sessionStorage.getItem(TOKEN_KEY) ?? "";
      } catch {
        state.token = "";
      }
    }
    try {
      const stored = (localStorage.getItem(BASE_KEY) ?? "").replace(/\/+$/, "");
      state.base = MODE === "local" ? stored : "";
    } catch {
      state.base = "";
    }
  }
  var audio = $("audio");
  var art = new CoverArt($("cover-img"), $("cover"), $("cover-initial"));
  function coverUrl(track) {
    if (state.mode !== "server" || !track.has_cover || typeof track.id !== "number")
      return null;
    return apiUrl(`/cover/${track.id}`);
  }
  function resolveSrc(track) {
    const file = track.key ? state.localFiles.get(track.key) : undefined;
    if (file)
      return URL.createObjectURL(file);
    if (typeof track.id !== "number")
      return null;
    return apiUrl(`/stream/${track.id}`);
  }
  var player = new Player(audio, {
    resolveSrc,
    recordPlay(track) {
      if (state.mode !== "server" || typeof track.id !== "number")
        return;
      api.recordPlay(track.id).catch(() => {});
    },
    loadLyrics(track) {
      lyrics.load(track);
    }
  });
  var deck = new Deck(player, art, { coverUrl });
  var lyrics = new LyricsView($("lyrics"), $("lyrics-body"), $("btn-lyrics"), $("lyrics-close"), player);
  var spectrum = new Spectrum($("spectrum"), audio);
  var actions = {
    play(queue, kind, index) {
      player.setQueue(queue, kind);
      player.playAt(index);
    },
    addToPlaylist(track) {
      openPlaylistPicker(track);
    },
    openPlaylist(id) {
      openPlaylist(id);
    },
    backToPlaylists() {
      state.playlistId = null;
      renderList(listCtx);
    },
    createPlaylist() {
      createPlaylistFlow();
    },
    startScan() {
      scan();
    },
    openFolders() {
      openFolders();
    },
    pickLocalFiles() {
      pickLocalFiles();
    },
    connect() {
      openConnect();
    }
  };
  var listCtx = { player, actions };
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
  function paintStatus() {
    const bar = $("statusbar");
    const hint = "空格 播放 · ← → 快退快进 · L 歌词 · / 搜索";
    if (state.mode === "local") {
      bar.replaceChildren(el("span", null, "离线预览模式 · 文件不上传"), el("span", "hint", "选文件后可直接试听"));
      return;
    }
    const status = state.status;
    if (!status) {
      bar.replaceChildren(el("span", null, "正在连接 Butler…"));
      return;
    }
    const bits = [`曲库 ${status.tracks} 首`, `${status.folders.length} 个目录`];
    if (status.scanning)
      bits.push("扫描中…");
    else if (status.last_scan?.duration_ms !== undefined) {
      bits.push(`上次扫描 ${(status.last_scan.duration_ms / 1000).toFixed(1)}s`);
    }
    bar.replaceChildren(el("span", null, bits.join(" · ")), el("span", "hint", hint));
    $("stat").textContent = `${status.tracks} 首`;
  }
  async function loadLibrary() {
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
  async function loadPlaylists() {
    if (state.mode === "local") {
      state.playlists = [];
      return;
    }
    const data = await api.playlists();
    state.playlists = data.items ?? [];
  }
  async function openPlaylist(id) {
    state.playlistId = id;
    try {
      const data = await api.playlistTracks(id);
      state.playlistTracks = data.items ?? [];
    } catch (error) {
      toast(`读不到歌单：${error.message}`);
      return;
    }
    player.setQueue(currentItems(), "playlists");
    renderList(listCtx);
  }
  async function createPlaylistFlow() {
    if (state.mode === "local") {
      toast("离线模式不能存歌单，接入 Butler 后可用");
      return;
    }
    const name = window.prompt("歌单名字", "新歌单");
    if (!name)
      return;
    try {
      await api.createPlaylist(name);
      await loadPlaylists();
      await switchTab("playlists");
      toast(`已建「${name}」`);
    } catch (error) {
      toast(`建不了歌单：${error.message}`);
    }
  }
  function openPlaylistPicker(track) {
    if (state.mode === "local") {
      toast("离线模式不能存歌单，接入 Butler 后可用");
      return;
    }
    if (typeof track.id !== "number")
      return;
    const trackId = track.id;
    const layer = sheet();
    layer.card.append(el("h3", null, "加入歌单"));
    layer.card.append(el("p", "lead", `《${track.title || "未命名"}》`));
    if (!state.playlists.length) {
      const only = el("button", "btn", "先建一个歌单");
      only.type = "button";
      only.addEventListener("click", () => {
        layer.close();
        createPlaylistFlow();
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
          if (state.playlistId === playlist.id)
            await openPlaylist(playlist.id);
          toast(`已加到「${playlist.name}」`);
        } catch (error) {
          toast(`加不进去：${error.message}`);
        }
      });
      item.append(add);
      layer.card.append(item);
    }
  }
  function openFolders() {
    const layer = sheet();
    layer.card.append(el("h3", null, "音乐目录"));
    layer.card.append(el("p", "lead", "只读：扫描只建索引，不改名、不移动、不写标签。可以加多个目录。"));
    if (state.mode === "local") {
      layer.card.append(el("p", "lead", "现在是离线预览模式，读不到目录。用 `butler music` 或面板第七屏打开就能扫整库。"));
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
            if (state.status)
              state.status.folders = state.folders;
            paint();
            paintStatus();
          } catch (error) {
            toast(`移除失败：${error.message}`);
          }
        });
        item.append(remove);
        listBox.append(item);
      }
    };
    state.folders = state.status?.folders ?? state.folders;
    paint();
    const form = el("div", "folder-add");
    const input = el("input");
    input.placeholder = "/home/you/Music";
    const add = el("button", "btn", "加入");
    add.type = "button";
    const submit = async () => {
      const path = input.value.trim();
      if (!path)
        return;
      try {
        const data = await api.addFolder(path);
        state.folders = data.folders ?? [];
        if (state.status)
          state.status.folders = state.folders;
        input.value = "";
        paint();
        paintStatus();
        toast("目录已加入，点「扫描」开始建索引");
      } catch (error) {
        toast(error.message);
      }
    };
    add.addEventListener("click", () => void submit());
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter")
        submit();
    });
    form.append(input, add);
    layer.card.append(form);
    const scanBtn = el("button", "btn", "扫描这些目录");
    scanBtn.type = "button";
    scanBtn.addEventListener("click", () => {
      layer.close();
      scan();
    });
    layer.card.append(scanBtn);
  }
  async function scan() {
    if (state.mode === "local") {
      pickLocalFiles();
      return;
    }
    const button = $("btn-scan");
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
      toast(`扫描失败：${error.message}`);
    } finally {
      button.disabled = false;
    }
  }
  async function pollScan() {
    for (let i = 0;i < 600; i += 1) {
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
  function adoptFiles(files) {
    let added = 0;
    for (const file of files) {
      const key = `${file.name}-${file.size}`;
      if (state.localFiles.has(key))
        continue;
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
        has_cover: false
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
    if (!player.current)
      player.playAt(0);
    renderList(listCtx);
    toast(state.mode === "local" ? `已载入 ${added} 首（离线试听，文件不出本机）` : `已载入 ${added} 首临时试听（不入库；要入库请加目录后扫描）`);
  }
  function pickLocalFiles() {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.accept = "audio/*,.mp3,.flac,.m4a,.aac,.wav,.ogg,.opus";
    input.addEventListener("change", () => {
      const files = [...input.files ?? []];
      if (files.length)
        adoptFiles(files);
    });
    input.click();
  }
  var AUDIO_NAME = /\.(mp3|flac|m4a|aac|ogg|oga|opus|wav)$/i;
  window.addEventListener("dragover", (event) => {
    event.preventDefault();
  });
  window.addEventListener("drop", (event) => {
    event.preventDefault();
    const dropped = event.dataTransfer?.files;
    if (!dropped || !dropped.length)
      return;
    const files = [...dropped].filter((file) => file.type.startsWith("audio/") || AUDIO_NAME.test(file.name));
    if (!files.length) {
      toast("没识别到音频文件（支持 mp3 / flac / m4a / aac / ogg / opus / wav）");
      return;
    }
    adoptFiles(files);
  });
  function paintMediaSession() {
    const track = player.current;
    if (!track || !("mediaSession" in navigator))
      return;
    try {
      const cover = coverUrl(track);
      navigator.mediaSession.metadata = new MediaMetadata({
        title: track.title || "未命名",
        artist: track.artist || "未知艺术家",
        album: track.album || "",
        artwork: cover ? [{ src: cover, sizes: "512x512" }] : []
      });
      navigator.mediaSession.setActionHandler("previoustrack", () => player.prev());
      navigator.mediaSession.setActionHandler("nexttrack", () => player.next());
      navigator.mediaSession.setActionHandler("play", () => void player.start());
      navigator.mediaSession.setActionHandler("pause", () => audio.pause());
    } catch {}
  }
  async function switchTab(tab) {
    state.tab = tab;
    if (tab !== "playlists")
      state.playlistId = null;
    document.querySelectorAll("#tabs .tab").forEach((node) => {
      node.classList.toggle("active", node.dataset.tab === tab);
    });
    if (tab === "recent" && state.mode === "server") {
      try {
        const data = await api.recent(30);
        state.recent = data.items ?? [];
      } catch (error) {
        toast(`读不到播放记录：${error.message}`);
      }
    }
    if (tab === "playlists" && state.mode === "server") {
      try {
        await loadPlaylists();
        if (state.playlists.length === 1)
          await openPlaylist(state.playlists[0].id);
      } catch (error) {
        toast(`读不到歌单：${error.message}`);
      }
    }
    player.setQueue(currentItems(), tab);
    renderList(listCtx);
  }
  $("tabs").addEventListener("click", (event) => {
    const tab = event.target.closest(".tab");
    const name = tab?.dataset.tab;
    if (name === "library" || name === "recent" || name === "playlists")
      switchTab(name);
  });
  $("q").addEventListener("input", (event) => {
    state.query = event.target.value;
    renderList(listCtx);
  });
  $("btn-keys").addEventListener("click", () => {
    const layer = sheet();
    layer.card.append(el("h3", null, "快捷键"));
    layer.card.append(el("p", "lead", "焦点不在搜索框时生效。"));
    const grid = el("div", "key-list");
    const rows = [
      ["空格", "播放 / 暂停"],
      ["← →", "后退 / 前进 5 秒"],
      ["↑ ↓", "音量"],
      ["N / P", "下一首 / 上一首"],
      ["M", "静音"],
      ["L", "歌词"],
      ["/ 或 F", "搜索"]
    ];
    for (const [key, label] of rows)
      grid.append(el("kbd", null, key), el("span", null, label));
    layer.card.append(grid);
    const note = el("p", "lead");
    note.style.marginTop = "16px";
    note.textContent = "点歌词某一行可以直接跳到那一句；把文件拖进窗口也能直接试听。";
    layer.card.append(note);
  });
  $("btn-connect").addEventListener("click", () => openConnect());
  $("btn-folder").addEventListener("click", () => openFolders());
  $("btn-scan").addEventListener("click", () => void scan());
  document.addEventListener("keydown", (event) => {
    const active = document.activeElement;
    const typing = !!active && ["INPUT", "TEXTAREA"].includes(active.tagName);
    if (event.key === "Escape") {
      if (typing && active) {
        active.blur();
        return;
      }
      if (lyrics.visible)
        lyrics.hide();
      return;
    }
    if (typing)
      return;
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
        $("q").focus();
        break;
      default:
        break;
    }
  });
  window.addEventListener("resize", () => {
    spectrum.resize();
    spectrum.draw();
  });
  var DEFAULT_BASE = "http://127.0.0.1:5001";
  function applyModeChrome() {
    const local = state.mode === "local";
    $("brand-sub").textContent = local ? "离线预览" : "本地音乐";
    $("btn-scan").textContent = local ? "选文件" : "扫描";
    $("btn-connect").hidden = !local;
  }
  function openConnect() {
    const layer = sheet();
    layer.card.append(el("h3", null, "连接 Butler"));
    layer.card.append(el("p", "lead", "接上之后，这里用的就是 Butler 已经索引好的那份曲库：封面、歌词、歌单、播放记录都在服务端，不重新扫一遍。"));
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
        } catch {}
        layer.close();
        applyModeChrome();
        await loadLibrary();
        toast(`已连上：${data.status.tracks} 首 · ${data.status.folders.length} 个目录`);
      } catch (error) {
        state.base = previous.base;
        state.token = previous.token;
        const detail = error.message || "连不上";
        toast(`连不上：${detail}。确认 butler tui 在跑，地址与令牌对得上`);
      } finally {
        ok.disabled = false;
      }
    };
    ok.addEventListener("click", () => void submit());
    token.addEventListener("keydown", (event) => {
      if (event.key === "Enter")
        submit();
    });
    form.append(url, token, ok);
    layer.card.append(form);
    layer.card.append(el("p", "lead", "地址以 `butler open` 打印的为准（默认 127.0.0.1:5001，开了 https 就用 https）；令牌在仓库的 data/api_token。"));
  }
  function showTokenGate(message) {
    const layer = sheet();
    layer.card.append(el("h3", null, "需要访问令牌"));
    layer.card.append(el("p", "lead", message || "网关要求 Bearer token。可以在终端跑 `butler open`，里面那条链接自带令牌。"));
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
      } catch {}
      layer.close();
      await boot();
    };
    ok.addEventListener("click", () => void submit());
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter")
        submit();
    });
    form.append(input, ok);
    layer.card.append(form);
  }
  async function boot() {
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
      const apiError = error;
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
  window.__aura = {
    toggle: () => player.toggle(),
    next: () => player.next(),
    prev: () => player.prev(),
    seek: (seconds) => player.seek(seconds),
    state: () => ({
      mode: state.mode,
      playing: player.playing,
      track: player.current ? player.current.title : null,
      count: player.queue.length,
      library: state.library.length,
      time: Math.round(player.currentTime * 10) / 10,
      duration: Math.round(player.duration * 10) / 10
    })
  };
  boot();
})();
