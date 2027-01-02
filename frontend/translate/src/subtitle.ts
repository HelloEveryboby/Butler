/**
 * Butler Translate · 视频字幕双语
 *
 * 在 YouTube / Bilibili / 任意带原生 <video><track> 的页面上，把字幕变成
 * 「原文 + 译文」双语覆盖层（位置、顺序、学习模式均可设）。
 *
 * 不跟播放器内部状态较劲：每 220ms 读一次当前字幕文本（YouTube/B站读字幕 DOM，
 * 其他播放器读 video.textTracks 的 activeCues），变了一句话才发一次翻译请求，
 * 同句命中本地缓存。站点用 SPA 换视频也不用重挂监听。
 */

interface Window {
  __butlerSubtitleInjected?: boolean;
}

(() => {
  if (window.__butlerSubtitleInjected) return;
  window.__butlerSubtitleInjected = true;

  type Settings = ButlerShared.Settings;

  let settings: Settings = { ...ButlerShared.DEFAULT_SETTINGS };
  let siteRule: ButlerShared.SiteRule | null = null;
  /** 弹窗/快捷键临时开关；null 表示跟随设置 */
  let forcedOn: boolean | null = null;

  let box: HTMLDivElement | null = null;
  let boxHost: HTMLElement | null = null;
  let boxSource: HTMLElement | null = null;
  let boxTarget: HTMLElement | null = null;
  let seq = 0;
  let lastSource = "";
  let hideTimer = 0;
  let tickTimer = 0;
  let currentlyHiddenOrig: Element | null = null;
  let started = false;
  const cache = new Map<string, string>();

  function normalize(text: string): string {
    return String(text || "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function isYoutube(): boolean {
    return /(^|\.)youtube\.com$|(^|\.)youtu\.be$/.test(location.hostname);
  }

  function isBilibili(): boolean {
    return /(^|\.)bilibili\.com$/.test(location.hostname);
  }

  function currentAdapter(): ButlerShared.SiteAdapter | null {
    return ButlerShared.matchSiteAdapter(location.href);
  }

  function supported(): boolean {
    const adapter = currentAdapter();
    return (
      isYoutube() ||
      isBilibili() ||
      Boolean(adapter && adapter.kind === "video") ||
      Boolean(document.querySelector("video"))
    );
  }

  function enabled(): boolean {
    if (siteRule?.action === "never") return false;
    if (!settings.subtitleEnabled) return false;
    if (forcedOn !== null) return forcedOn;
    return settings.subtitleAuto && supported();
  }

  // ── 覆盖层 ──
  function ensureBox(host: HTMLElement): void {
    if (box && boxHost === host && box.isConnected) {
      applyBoxStyle();
      return;
    }
    destroyBox();
    if (getComputedStyle(host).position === "static") {
      host.style.position = "relative";
    }
    const node = document.createElement("div");
    node.className = "butler-subtitle-box";
    node.setAttribute("aria-live", "polite");
    const source = document.createElement("div");
    source.className = "butler-subtitle-source";
    const target = document.createElement("div");
    target.className = "butler-subtitle-target";
    node.appendChild(source);
    node.appendChild(target);
    host.appendChild(node);
    box = node;
    boxHost = host;
    boxSource = source;
    boxTarget = target;
    applyBoxStyle();
  }

  function applyBoxStyle(): void {
    if (!box) return;
    box.dataset.order = settings.subtitleOrder;
    box.dataset.mode = settings.subtitleMode;
    box.dataset.learning = settings.subtitleLearning ? "1" : "0";
    const size = Math.min(48, Math.max(12, Number(settings.subtitleFontSize) || 22));
    box.style.setProperty("--butler-sub-size", `${size}px`);
  }

  function destroyBox(): void {
    if (box) box.remove();
    box = null;
    boxHost = null;
    boxSource = null;
    boxTarget = null;
  }

  function clearOrigHidden(): void {
    if (currentlyHiddenOrig) {
      currentlyHiddenOrig.classList.remove("butler-sub-orig-hidden");
      currentlyHiddenOrig = null;
    }
  }

  function hideOrig(el: Element | null): void {
    if (currentlyHiddenOrig && currentlyHiddenOrig !== el) clearOrigHidden();
    if (el) {
      el.classList.add("butler-sub-orig-hidden");
      currentlyHiddenOrig = el;
    }
  }

  function hideBox(): void {
    if (box) box.style.display = "none";
    clearOrigHidden();
    lastSource = "";
  }

  function render(source: string, target: string): void {
    if (!box || !boxSource || !boxTarget) return;
    box.style.display = "flex";
    boxSource.textContent = source;
    boxTarget.textContent = target || "…";
  }

  function requestTranslation(source: string): void {
    const key = `${settings.target}\u0000${source}`;
    const hit = cache.get(key);
    if (hit) {
      render(source, hit);
      return;
    }
    const mySeq = ++seq;
    ButlerShared.rpcCall<ButlerShared.TextResult>("translate.text", {
      text: source,
      to: settings.target,
      from: "auto",
    })
      .then((data) => {
        const translated = normalize(data?.translated || "");
        if (!translated) return;
        cache.set(key, translated);
        if (cache.size > 400) {
          const first = cache.keys().next().value;
          if (first !== undefined) cache.delete(first);
        }
        if (mySeq !== seq || source !== lastSource) return;
        render(source, translated);
      })
      .catch(() => {
        /* 连不上后端时保留原文，不打断看视频 */
      });
  }

  function handleCaption(source: string, target?: string): void {
    const text = normalize(source);
    if (!text) {
      if (hideTimer) return;
      hideTimer = window.setTimeout(() => {
        hideTimer = 0;
        if (!normalize(lastSource)) hideBox();
      }, 900);
      return;
    }
    clearTimeout(hideTimer);
    hideTimer = 0;
    if (text === lastSource) return;
    lastSource = text;
    render(text, target || "…");
    requestTranslation(text);
  }

  // ── 站点适配 ──
  interface CaptionSnapshot {
    host: HTMLElement | null;
    text: string;
    orig?: Element | null;
  }

  function youtubeCaption(): CaptionSnapshot | null {
    const player = document.querySelector<HTMLElement>(".html5-video-player");
    if (!player) return null;
    const container = player.querySelector(".ytp-caption-window-container");
    const segments = [...player.querySelectorAll(".ytp-caption-segment")]
      .map((el) => (el.textContent || "").trim())
      .filter(Boolean);
    // YouTube 的字幕是逐词 span 累加到同一行，直接聚合成一句
    let text = "";
    if (segments.length) {
      text = segments.join(" ").replace(/\s+/g, " ").trim();
    } else if (container) {
      text = (container.textContent || "").replace(/\s+/g, " ").trim();
    }
    return { host: player, text, orig: container };
  }

  function bilibiliCaption(): CaptionSnapshot | null {
    const wrap = document.querySelector<HTMLElement>(
      ".bpx-player-subtitle-wrap, .bilibili-player-video-subtitle"
    );
    const host =
      document.querySelector<HTMLElement>(".bpx-player-video-area") ||
      document.querySelector<HTMLElement>("#bilibili-player") ||
      document.querySelector<HTMLElement>(".bpx-player-container");
    if (!host) return null;
    let text = "";
    if (wrap) {
      const lines = [...wrap.querySelectorAll(".bpx-player-subtitle-line, .diy-tag-content, span")]
        .map((el) => (el.textContent || "").trim())
        .filter(Boolean);
      text = (lines.length ? lines.join(" ") : wrap.textContent || "").replace(/\s+/g, " ").trim();
    }
    return { host, text, orig: wrap };
  }

  const observedTracks = new WeakSet<TextTrack>();

  function listenTrack(track: TextTrack): void {
    if (observedTracks.has(track)) return;
    observedTracks.add(track);
    try {
      if (track.mode === "disabled") track.mode = "hidden";
    } catch {
      /* 某些播放器不允许改 mode */
    }
  }

  function genericCaption(): CaptionSnapshot | null {
    const videos = [...document.querySelectorAll<HTMLVideoElement>("video")];
    for (const video of videos) {
      if (!video.isConnected) continue;
      const tracks = video.textTracks ? [...video.textTracks] : [];
      let text = "";
      for (const track of tracks) {
        listenTrack(track);
        const cues = track.activeCues;
        if (cues && cues.length) {
          const parts: string[] = [];
          for (let i = 0; i < cues.length; i += 1) {
            const cue = cues[i] as VTTCue;
            if (cue && cue.text) parts.push(cue.text.replace(/<[^>]+>/g, " "));
          }
          const joined = parts.join(" ").replace(/\s+/g, " ").trim();
          if (joined) text = joined;
        }
      }
      const host = video.parentElement || document.body;
      if (host) return { host, text, orig: null };
    }
    return null;
  }

  /** 内置站点适配表驱动：Netflix / Prime Video / Disney+ / Vimeo 等读取站点字幕容器。 */
  function adapterCaption(): CaptionSnapshot | null {
    const adapter = currentAdapter();
    if (!adapter || adapter.kind !== "video" || !adapter.captionSelector) return null;
    let container: HTMLElement | null = null;
    try {
      container = document.querySelector<HTMLElement>(adapter.captionSelector);
    } catch {
      container = null;
    }
    if (!container) return null;
    let text = "";
    if (adapter.captionItemSelector) {
      try {
        const items = [...container.querySelectorAll(adapter.captionItemSelector)]
          .map((el) => (el.textContent || "").replace(/\s+/g, " ").trim())
          .filter(Boolean);
        text = items.join(" ").trim();
      } catch {
        text = "";
      }
    } else {
      text = (container.textContent || "").replace(/\s+/g, " ").trim();
    }
    const host =
      container.closest<HTMLElement>(
        ".html5-video-player, [class*='player'], [class*='Player'], video"
      ) ||
      container.parentElement ||
      container;
    return { host, text, orig: container };
  }

  function tick(): void {
    if (!enabled()) {
      if (box || currentlyHiddenOrig) hideBox();
      return;
    }
    let snap: CaptionSnapshot | null = null;
    try {
      if (isYoutube()) snap = youtubeCaption();
      else if (isBilibili()) snap = bilibiliCaption();
      if (!snap) snap = adapterCaption();
      if (!snap) snap = genericCaption();
    } catch {
      snap = null;
    }
    if (!snap || !snap.host) {
      if (box && box.style.display !== "none") hideBox();
      return;
    }
    const text = normalize(snap.text);
    if (!text) {
      // 字幕间隙：先别急着清，handleCaption 里的防抖会兜底
      handleCaption("");
      return;
    }
    if (ButlerShared.looksLikeTargetLang(text, settings.target)) {
      // 原字幕就是目标语言：保留播放器原生字幕，不画我们的层
      if (text !== lastSource) {
        lastSource = text;
        hideBox();
      }
      return;
    }
    ensureBox(snap.host);
    hideOrig(snap.orig || null);
    handleCaption(text);
  }

  function start(): void {
    if (started) return;
    started = true;
    tickTimer = window.setInterval(tick, 220);
    tick();
  }

  function stop(): void {
    started = false;
    clearInterval(tickTimer);
    clearTimeout(hideTimer);
    hideBox();
    destroyBox();
  }

  function refresh(): void {
    if (enabled()) start();
    else stop();
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "sync") return;
    let touched = false;
    for (const key of Object.keys(changes)) {
      if (key in ButlerShared.DEFAULT_SETTINGS) {
        (settings as unknown as Record<string, unknown>)[key] = changes[key].newValue;
        touched = true;
      }
    }
    if (!touched) return;
    if (changes.siteRules) {
      siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
    }
    if (changes.subtitleEnabled && !settings.subtitleEnabled) forcedOn = null;
    refresh();
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message) return undefined;
    if (message.type === "butler-subtitle-toggle") {
      forcedOn = message.on === undefined ? !enabled() : Boolean(message.on);
      if (forcedOn && !settings.subtitleEnabled) {
        void ButlerShared.saveSettings({ subtitleEnabled: true });
      }
      refresh();
      sendResponse({ ok: true, on: enabled() });
      return true;
    }
    if (message.type === "butler-subtitle-status") {
      sendResponse({ on: enabled(), running: started });
      return true;
    }
    return undefined;
  });

  ButlerShared.loadSettings().then((loaded) => {
    settings = loaded;
    siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
    if (!/^https?:/.test(location.href)) return;
    // 等页面 DOM（播放器常常后挂载），enabled() 在 tick 里每 220ms 复查
    refresh();
  });
})();
