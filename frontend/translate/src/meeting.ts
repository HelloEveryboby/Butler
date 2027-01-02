/**
 * Butler Translate · 会议同传（网页会议实时字幕翻译）
 *
 * 支持 Google Meet / Zoom Web / Microsoft Teams / 腾讯会议 / 飞书会议 / Webex 等
 * 带实时字幕（CC / live caption）的网页会议：轮询会议页面的字幕容器，
 * 检测到新句子就调用本地后端翻译，并在页面底部以双语浮层展示。
 *
 * 说明：这里复用会议软件/网页自带的语音识别字幕，不在浏览器里重复做语音识别；
 * 翻译仍全部走本机 Butler 后端（ws://127.0.0.1:8765），不上传会议音频。
 */

interface Window {
  __butlerMeetingInjected?: boolean;
}

(() => {
  if (window.__butlerMeetingInjected) return;
  window.__butlerMeetingInjected = true;

  type Settings = ButlerShared.Settings;

  let settings: Settings = { ...ButlerShared.DEFAULT_SETTINGS };
  let siteRule: ButlerShared.SiteRule | null = null;
  const adapter: ButlerShared.SiteAdapter | null = ButlerShared.matchSiteAdapter(location.href);
  /** 快捷键/消息临时开关；null 表示跟随设置 */
  let forcedOn: boolean | null = null;

  let panel: HTMLDivElement | null = null;
  let sourceEl: HTMLElement | null = null;
  let targetEl: HTMLElement | null = null;
  let statusEl: HTMLElement | null = null;
  let started = false;
  let tickTimer = 0;
  let seq = 0;
  let lastText = "";
  let translatedCount = 0;
  const cache = new Map<string, string>();

  function normalize(text: string): string {
    return String(text || "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function enabled(): boolean {
    if (!adapter || adapter.kind !== "meeting") return false;
    if (siteRule?.action === "never") return false;
    if (forcedOn !== null) return forcedOn && (settings.meetingEnabled || forcedOn);
    return settings.meetingEnabled && settings.meetingAuto;
  }

  function applyPanelStyle(): void {
    if (!panel) return;
    panel.dataset.showSource = settings.meetingShowSource ? "1" : "0";
    const size = Math.min(40, Math.max(12, Number(settings.meetingFontSize) || 20));
    panel.style.setProperty("--butler-meeting-size", `${size}px`);
  }

  function ensurePanel(): void {
    if (panel && panel.isConnected) {
      applyPanelStyle();
      return;
    }
    const node = document.createElement("div");
    node.className = "butler-meeting-panel";
    node.dataset.adapter = adapter?.id || "";
    node.setAttribute("role", "status");
    node.setAttribute("aria-live", "polite");

    const head = document.createElement("div");
    head.className = "butler-meeting-head";
    const dot = document.createElement("span");
    dot.className = "butler-meeting-dot";
    const title = document.createElement("span");
    title.className = "butler-meeting-title";
    title.textContent = "会议同传 · Butler";
    const site = document.createElement("span");
    site.className = "butler-meeting-site";
    site.textContent = adapter?.name || "";
    const collapse = document.createElement("button");
    collapse.type = "button";
    collapse.className = "butler-meeting-collapse";
    collapse.textContent = "收起";
    collapse.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const collapsed = node.classList.toggle("collapsed");
      collapse.textContent = collapsed ? "展开" : "收起";
    });
    head.appendChild(dot);
    head.appendChild(title);
    head.appendChild(site);
    head.appendChild(collapse);

    const body = document.createElement("div");
    body.className = "butler-meeting-body";
    const source = document.createElement("div");
    source.className = "butler-meeting-source";
    const target = document.createElement("div");
    target.className = "butler-meeting-target";
    target.textContent = "等待会议字幕…";
    body.appendChild(source);
    body.appendChild(target);

    const foot = document.createElement("div");
    foot.className = "butler-meeting-foot";
    statusEl = foot;

    node.appendChild(head);
    node.appendChild(body);
    node.appendChild(foot);
    node.addEventListener("mousedown", (event) => event.stopPropagation());
    document.documentElement.appendChild(node);
    panel = node;
    sourceEl = source;
    targetEl = target;
    applyPanelStyle();
  }

  function updateFoot(): void {
    if (!statusEl) return;
    statusEl.textContent = translatedCount
      ? `本地翻译 · 已同传 ${translatedCount} 句 · 读取会议自带字幕`
      : "读取会议自带实时字幕 · 本地翻译";
  }

  function render(source: string, target: string): void {
    ensurePanel();
    if (!panel || !sourceEl || !targetEl) return;
    panel.style.display = "block";
    sourceEl.textContent = source;
    targetEl.textContent = target;
    updateFoot();
  }

  function destroyPanel(): void {
    if (panel) panel.remove();
    panel = null;
    sourceEl = null;
    targetEl = null;
    statusEl = null;
  }

  // ── 字幕抓取（按适配器的选择器） ──
  function isVisible(node: HTMLElement): boolean {
    try {
      if (!node.getClientRects().length) return false;
      const style = getComputedStyle(node);
      return style.display !== "none" && style.visibility !== "hidden" && style.opacity !== "0";
    } catch {
      return false;
    }
  }

  function readCaption(): string {
    if (!adapter || !adapter.captionSelector) return "";
    let nodes: HTMLElement[] = [];
    try {
      nodes = [...document.querySelectorAll<HTMLElement>(adapter.captionSelector)];
    } catch {
      return "";
    }
    const parts: string[] = [];
    for (const node of nodes) {
      if (!isVisible(node)) continue;
      let blocks: string[] = [];
      if (adapter.captionItemSelector) {
        try {
          blocks = [...node.querySelectorAll(adapter.captionItemSelector)]
            .filter((el) => isVisible(el as HTMLElement))
            .map((el) => normalize((el as HTMLElement).innerText || el.textContent || ""));
        } catch {
          blocks = [];
        }
      }
      if (!blocks.length) {
        blocks = [normalize(node.innerText || node.textContent || "")];
      }
      let text = blocks.filter(Boolean).join(" ");
      if (!text || text.length > 600) continue;
      parts.push(text);
    }
    // 同一个字幕可能被外层容器和内层节点同时匹配：去重并按页面顺序拼接
    const unique: string[] = [];
    for (const part of parts) {
      if (!unique.some((existing) => existing === part || existing.includes(part))) {
        unique.push(part);
      }
    }
    return normalize(unique.slice(-4).join(" "));
  }

  function requestTranslation(source: string): void {
    const key = `${settings.target}\u0000${source}`;
    const hit = cache.get(key);
    if (hit) {
      translatedCount += 1;
      render(source, hit);
      return;
    }
    const mySeq = ++seq;
    render(source, "翻译中…");
    ButlerShared.rpcCall<ButlerShared.TextResult>("translate.text", {
      text: source,
      to: settings.target,
      from: "auto",
    })
      .then((data) => {
        const translated = normalize(data?.translated || "");
        if (!translated) return;
        cache.set(key, translated);
        if (cache.size > 300) {
          const first = cache.keys().next().value;
          if (first !== undefined) cache.delete(first);
        }
        if (mySeq !== seq || source !== lastText) return;
        translatedCount += 1;
        render(source, translated);
      })
      .catch((error: unknown) => {
        if (mySeq !== seq) return;
        render(source, `翻译失败：${String((error as Error)?.message || error)}`);
      });
  }

  function tick(): void {
    if (!enabled()) {
      destroyPanel();
      lastText = "";
      return;
    }
    let text = "";
    try {
      text = readCaption();
    } catch {
      text = "";
    }
    if (!text) return;
    if (text === lastText) return;
    lastText = text;
    if (ButlerShared.looksLikeTargetLang(text, settings.target)) {
      ensurePanel();
      if (sourceEl) sourceEl.textContent = text;
      if (targetEl) targetEl.textContent = "（原文已是目标语言，无需翻译）";
      return;
    }
    requestTranslation(text);
  }

  function start(): void {
    if (started) return;
    started = true;
    ensurePanel();
    tickTimer = window.setInterval(tick, 350);
    tick();
  }

  function stop(): void {
    started = false;
    clearInterval(tickTimer);
    tickTimer = 0;
    seq += 1;
    lastText = "";
    destroyPanel();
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
    if (changes.meetingEnabled && !settings.meetingEnabled) forcedOn = null;
    if (changes.meetingShowSource || changes.meetingFontSize) applyPanelStyle();
    refresh();
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message) return undefined;
    if (message.type === "butler-meeting-toggle") {
      const next = message.on === undefined ? !enabled() : Boolean(message.on);
      forcedOn = next;
      if (next && !settings.meetingEnabled) {
        void ButlerShared.saveSettings({ meetingEnabled: true });
      }
      refresh();
      if (next && enabled()) tick();
      sendResponse({ ok: true, on: enabled(), adapter: adapter?.id || null });
      return true;
    }
    if (message.type === "butler-meeting-status") {
      sendResponse({
        on: enabled(),
        running: started,
        adapter: adapter?.id || null,
        text: lastText,
      });
      return true;
    }
    return undefined;
  });

  if (!adapter || adapter.kind !== "meeting") return;

  ButlerShared.loadSettings().then((loaded) => {
    settings = loaded;
    siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
    if (!/^https?:/.test(location.href)) return;
    refresh();
  });
})();
