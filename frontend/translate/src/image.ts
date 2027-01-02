/**
 * Butler Translate · 图片 / 漫画翻译（OCR + 气泡级原位重绘）
 *
 * 交互（对齐沉浸式翻译的图片/漫画翻译）：
 *   - 鼠标悬停在网页大图上，右上角浮出「译图」小按钮；点击 → 本地 OCR + 翻译；
 *   - 右键图片 →「用 Butler 翻译图片」同样生效（由 background 的右键菜单转发到本脚本）；
 *   - 漫画适配站点（WEBTOON / Pixiv / MangaDex 等）底部出现「译本页漫画」工具条，
 *     可一次翻译本页所有漫画图（mangaAuto 打开时进入页面自动开始）。
 *
 * 结果呈现：
 *   1. 文本浮层（原有）：列出识别到的原文与译文；
 *   2. 气泡级原位重绘（imageOverlay）：按 OCR 返回的 regions[].bbox，
 *      在图片上方铺一层透明 canvas —— 用气泡底色擦掉原文区域，按原位置/原色
 *      把译文自动缩放进气泡（支持「显示原文 / 显示译文」切换）。
 *
 * 图片下载与 OCR/翻译都走 background → 本地 Butler 后端（translate.image），
 * 内容脚本不直接跨域抓图，也不依赖任何云端 OCR。
 */

interface Window {
  __butlerImageInjected?: boolean;
}

(() => {
  if (window.__butlerImageInjected) return;
  window.__butlerImageInjected = true;

  type Settings = ButlerShared.Settings;
  type ImageResult = ButlerShared.ImageTranslateResult & { ok?: boolean; error?: string };

  let settings: Settings = { ...ButlerShared.DEFAULT_SETTINGS };
  let siteRule: ButlerShared.SiteRule | null = null;
  let adapter: ButlerShared.SiteAdapter | null = null;

  let button: HTMLButtonElement | null = null;
  let buttonTarget: HTMLImageElement | null = null;
  let hideButtonTimer = 0;
  let panel: HTMLDivElement | null = null;
  let mangaBar: HTMLDivElement | null = null;
  let mangaAutoStarted = false;
  let mangaBusy = false;

  interface OverlayState {
    el: HTMLDivElement;
    canvas: HTMLCanvasElement;
    toggle: HTMLButtonElement;
    showingOriginal: boolean;
  }

  const overlays = new Map<HTMLImageElement, OverlayState>();

  function active(): boolean {
    return settings.imageEnabled && siteRule?.action !== "never";
  }

  function isBigImage(img: HTMLImageElement): boolean {
    const w = img.naturalWidth || img.width || 0;
    const h = img.naturalHeight || img.height || 0;
    if (w < 160 || h < 120) return false;
    const rect = img.getBoundingClientRect();
    return rect.width >= 120 && rect.height >= 80;
  }

  // ── 悬停「译图」按钮 ──
  function removeButton(): void {
    if (button) button.remove();
    button = null;
    buttonTarget = null;
  }

  function showButton(img: HTMLImageElement): void {
    if (!settings.imageHoverButton || !active() || !isBigImage(img)) return;
    clearTimeout(hideButtonTimer);
    if (button && buttonTarget === img) return;
    removeButton();
    const rect = img.getBoundingClientRect();
    const node = document.createElement("button");
    node.type = "button";
    node.className = "butler-img-btn";
    node.textContent = "译图";
    node.title = "Butler 图片翻译（本地 OCR + 气泡重绘）";
    node.style.left = `${rect.right + window.scrollX - 34}px`;
    node.style.top = `${rect.top + window.scrollY + 6}px`;
    node.addEventListener("mousedown", (event) => event.stopPropagation());
    node.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      removeButton();
      void translateImage(img.currentSrc || img.src, img);
    });
    node.addEventListener("mouseenter", () => clearTimeout(hideButtonTimer));
    node.addEventListener("mouseleave", () => scheduleHideButton());
    document.documentElement.appendChild(node);
    button = node;
    buttonTarget = img;
  }

  function scheduleHideButton(): void {
    clearTimeout(hideButtonTimer);
    hideButtonTimer = window.setTimeout(removeButton, 320);
  }

  document.addEventListener(
    "mouseover",
    (event) => {
      if (!active() || !settings.imageHoverButton) return;
      const target = event.target;
      if (!(target instanceof HTMLImageElement)) return;
      showButton(target);
    },
    true
  );

  document.addEventListener(
    "mouseout",
    (event) => {
      if (!button) return;
      const target = event.target;
      if (target === buttonTarget || target === button) scheduleHideButton();
    },
    true
  );

  // ── 文本结果浮层 ──
  function closePanel(): void {
    if (panel) panel.remove();
    panel = null;
  }

  function showPanel(rect: DOMRect | null, source: string, target: string, pending = false): void {
    closePanel();
    const node = document.createElement("div");
    node.className = "butler-img-panel";
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-label", "Butler 图片翻译");

    const close = document.createElement("button");
    close.type = "button";
    close.className = "butler-img-panel-close";
    close.textContent = "关闭";
    close.addEventListener("click", closePanel);
    node.appendChild(close);

    if (source) {
      const sourceNode = document.createElement("div");
      sourceNode.className = "butler-img-panel-source";
      sourceNode.textContent = source;
      node.appendChild(sourceNode);
    }
    const targetNode = document.createElement("div");
    targetNode.className = "butler-img-panel-target";
    targetNode.textContent = pending ? "识别中…" : target;
    node.appendChild(targetNode);

    node.addEventListener("mousedown", (event) => event.stopPropagation());
    node.style.left = "0px";
    node.style.top = "0px";
    document.documentElement.appendChild(node);

    const width = node.offsetWidth || 340;
    const viewW = document.documentElement.clientWidth || window.innerWidth;
    const scrollX = window.scrollX || 0;
    const scrollY = window.scrollY || 0;
    // 文本面板固定放在图片下方，避免盖住图片右上角的气泡覆盖层切换/关闭按钮
    let left = rect ? rect.left + scrollX : viewW + scrollX - width - 24;
    let top = rect ? rect.bottom + scrollY + 12 : window.innerHeight + scrollY - 240;
    left = Math.max(8 + scrollX, Math.min(left, viewW + scrollX - width - 8));
    top = Math.max(8 + scrollY, top);
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    panel = node;
  }

  function requestImage(url: string, to: string): Promise<ImageResult> {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(
          { type: "butler-image-translate-url", url, to },
          (response?: ImageResult) => {
            const lastError = chrome.runtime.lastError;
            if (lastError || !response) {
              resolve({ ok: false, error: lastError?.message || "后台无响应" });
              return;
            }
            resolve(response);
          }
        );
      } catch (error) {
        resolve({ ok: false, error: String((error as Error).message || error) });
      }
    });
  }

  async function translateImage(url: string, img: HTMLImageElement | null): Promise<void> {
    if (!url) return;
    const rect = img && img.isConnected ? img.getBoundingClientRect() : null;
    showPanel(rect, "", "", true);
    const response = await requestImage(url, settings.target);
    if (!response.ok) {
      showPanel(rect, "", `图片翻译失败：${response.error || "未知错误"}`);
      return;
    }
    showPanel(rect, response.text || "", response.translated || "（空）");
    if (settings.imageOverlay && img && img.isConnected) {
      const regions = (response.regions || []).filter(
        (region) => region && region.translated && region.translated.trim()
      );
      if (regions.length) drawOverlay(img, response);
    }
  }

  // ── 气泡级原位重绘 ──
  function clamp(value: number, min: number, max: number): number {
    return Math.max(min, Math.min(max, value));
  }

  function roundedRectPath(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    radius: number
  ): void {
    const r = Math.max(0, Math.min(radius, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function rgbCss(color: [number, number, number]): string {
    return `rgb(${Math.round(color[0])}, ${Math.round(color[1])}, ${Math.round(color[2])})`;
  }

  function estimateColors(
    sampleCtx: CanvasRenderingContext2D | null,
    box: { x0: number; y0: number; x1: number; y1: number },
    imgW: number,
    imgH: number
  ): { bg: [number, number, number]; fg: [number, number, number] } {
    const fallback = { bg: [255, 255, 255] as [number, number, number], fg: [17, 24, 39] as [number, number, number] };
    if (!sampleCtx) return fallback;
    const x0 = clamp(Math.floor(box.x0), 0, Math.max(0, imgW - 1));
    const y0 = clamp(Math.floor(box.y0), 0, Math.max(0, imgH - 1));
    const x1 = clamp(Math.ceil(box.x1), x0 + 1, imgW);
    const y1 = clamp(Math.ceil(box.y1), y0 + 1, imgH);
    const w = x1 - x0;
    const h = y1 - y0;
    let data: ImageData;
    try {
      data = sampleCtx.getImageData(x0, y0, w, h);
    } catch {
      return fallback;
    }
    const px = data.data;
    const at = (x: number, y: number): [number, number, number] => {
      const i = (y * w + x) * 4;
      return [px[i], px[i + 1], px[i + 2]];
    };
    // 1) 气泡底色：取外圈像素的平均值（气泡边沿通常是纯底色）
    let br = 0;
    let bg = 0;
    let bb = 0;
    let bn = 0;
    const step = Math.max(1, Math.floor(Math.max(w, h) / 48));
    for (let x = 0; x < w; x += step) {
      for (const y of [0, Math.min(h - 1, 1), Math.max(0, h - 1)]) {
        const [r, g, b] = at(x, y);
        br += r;
        bg += g;
        bb += b;
        bn += 1;
      }
    }
    for (let y = 0; y < h; y += step) {
      for (const x of [0, Math.min(w - 1, 1), Math.max(0, w - 1)]) {
        const [r, g, b] = at(x, y);
        br += r;
        bg += g;
        bb += b;
        bn += 1;
      }
    }
    const bgColor: [number, number, number] = bn
      ? [br / bn, bg / bn, bb / bn]
      : fallback.bg;
    // 2) 文字颜色：在框内挑一个与底色反差最大的像素（漫画通常就是描线色）
    const bgLum = 0.299 * bgColor[0] + 0.587 * bgColor[1] + 0.114 * bgColor[2];
    let best: [number, number, number] | null = null;
    let bestDist = 0;
    const innerStep = Math.max(1, Math.floor(Math.min(w, h) / 36));
    for (let y = 1; y < h - 1; y += innerStep) {
      for (let x = 1; x < w - 1; x += innerStep) {
        const color = at(x, y);
        const dr = color[0] - bgColor[0];
        const dg = color[1] - bgColor[1];
        const db = color[2] - bgColor[2];
        const dist = dr * dr + dg * dg + db * db;
        if (dist > bestDist) {
          bestDist = dist;
          best = color;
        }
      }
    }
    if (!best || bestDist < 1600) {
      return {
        bg: bgColor,
        fg: bgLum > 140 ? [17, 24, 39] : [248, 250, 252],
      };
    }
    return { bg: bgColor, fg: best };
  }

  function wrapText(
    ctx: CanvasRenderingContext2D,
    text: string,
    maxWidth: number
  ): string[] {
    const lines: string[] = [];
    const paragraphs = String(text || "").split(/\n+/);
    for (const paragraph of paragraphs) {
      let current = "";
      for (const ch of Array.from(paragraph)) {
        const candidate = current + ch;
        if (current && ctx.measureText(candidate).width > maxWidth) {
          // 英文尽量在空格处断行，避免把单词拆碎
          const lastSpace = current.lastIndexOf(" ");
          if (/[A-Za-z]/.test(ch) && lastSpace > current.length * 0.45) {
            lines.push(current.slice(0, lastSpace).trimEnd());
            current = current.slice(lastSpace + 1) + ch;
          } else {
            lines.push(current.trimEnd());
            current = ch === " " ? "" : ch;
          }
        } else {
          current = candidate;
        }
      }
      if (current.trim()) lines.push(current.trimEnd());
    }
    return lines.length ? lines : [String(text || "")];
  }

  function drawFittedText(
    ctx: CanvasRenderingContext2D,
    text: string,
    x: number,
    y: number,
    width: number,
    height: number,
    color: [number, number, number]
  ): void {
    if (!text.trim() || width <= 2 || height <= 2) return;
    const family =
      '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC","Source Han Sans SC",sans-serif';
    const maxSize = clamp(Math.min(height * 0.72, width / 2.2), 8, 72);
    let size = Math.round(maxSize);
    let chosenSize = 7;
    let lines: string[] = [text];
    let lineHeight = 7 * 1.18;
    for (; size >= 7; size -= 1) {
      ctx.font = `600 ${size}px ${family}`;
      lines = wrapText(ctx, text, Math.max(4, width - 2));
      chosenSize = size;
      lineHeight = size * 1.18;
      const fitsWidth = lines.every((line) => ctx.measureText(line).width <= width - 1);
      const fitsHeight = lines.length * lineHeight <= height + 1;
      if (fitsWidth && fitsHeight) break;
      if (size <= 8 && lines.length * lineHeight > height) break;
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, width, height);
    ctx.clip();
    ctx.fillStyle = rgbCss(color);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `600 ${chosenSize}px ${family}`;
    lineHeight = chosenSize * 1.18;
    const totalHeight = lines.length * lineHeight;
    let cursorY = y + (height - totalHeight) / 2 + lineHeight / 2;
    for (const line of lines) {
      ctx.fillText(line, x + width / 2, cursorY, Math.max(4, width));
      cursorY += lineHeight;
    }
    ctx.restore();
  }

  function drawOverlay(img: HTMLImageElement, result: ImageResult): boolean {
    closeOverlay(img);
    const canvas = document.createElement("canvas");
    const box = img.getBoundingClientRect();
    const naturalW = result.width || img.naturalWidth || Math.round(box.width) || 1;
    const naturalH = result.height || img.naturalHeight || Math.round(box.height) || 1;
    canvas.width = Math.max(1, Math.round(naturalW));
    canvas.height = Math.max(1, Math.round(naturalH));
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;

    // 采样画布：只用来读像素取色，失败（跨域污染）时退回白底黑字
    let sampleCtx: CanvasRenderingContext2D | null = null;
    try {
      const sample = document.createElement("canvas");
      sample.width = canvas.width;
      sample.height = canvas.height;
      const sctx = sample.getContext("2d", { willReadFrequently: true });
      if (sctx && img.complete && img.naturalWidth) {
        sctx.drawImage(img, 0, 0, sample.width, sample.height);
        // 触发一次读取以确认画布未被跨域污染
        sctx.getImageData(0, 0, 1, 1);
        sampleCtx = sctx;
      }
    } catch {
      sampleCtx = null;
    }

    let drawn = 0;
    for (const region of result.regions || []) {
      const translated = String(region.translated || "").trim();
      const source = String(region.source || "").trim();
      if (!translated || translated === source) continue;
      const w = canvas.width;
      const h = canvas.height;
      const x0 = clamp(region.bbox.x0, 0, w);
      const y0 = clamp(region.bbox.y0, 0, h);
      const x1 = clamp(region.bbox.x1, 0, w);
      const y1 = clamp(region.bbox.y1, 0, h);
      if (x1 - x0 < 4 || y1 - y0 < 4) continue;
      const pad = Math.max(2, Math.min(x1 - x0, y1 - y0) * 0.08);
      const bx0 = clamp(x0 - pad, 0, w);
      const by0 = clamp(y0 - pad, 0, h);
      const bx1 = clamp(x1 + pad, 0, w);
      const by1 = clamp(y1 + pad, 0, h);
      const bw = bx1 - bx0;
      const bh = by1 - by0;
      const { bg, fg } = estimateColors(
        sampleCtx,
        { x0: bx0, y0: by0, x1: bx1, y1: by1 },
        w,
        h
      );
      ctx.save();
      roundedRectPath(ctx, bx0, by0, bw, bh, Math.min(bw, bh) * 0.18);
      ctx.fillStyle = rgbCss(bg);
      ctx.fill();
      ctx.restore();
      drawFittedText(ctx, translated, bx0 + 2, by0 + 2, bw - 4, bh - 4, fg);
      drawn += 1;
    }
    if (!drawn) return false;

    const el = document.createElement("div");
    el.className = "butler-img-overlay";
    el.dataset.regions = String(drawn);
    el.appendChild(canvas);

    const tools = document.createElement("div");
    tools.className = "butler-img-overlay-tools";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "butler-img-overlay-toggle";
    toggle.textContent = "显示原文";
    const state: OverlayState = { el, canvas, toggle, showingOriginal: false };
    toggle.addEventListener("mousedown", (event) => event.stopPropagation());
    toggle.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      state.showingOriginal = !state.showingOriginal;
      el.classList.toggle("show-original", state.showingOriginal);
      toggle.textContent = state.showingOriginal ? "显示译文" : "显示原文";
    });
    const close = document.createElement("button");
    close.type = "button";
    close.className = "butler-img-overlay-close";
    close.textContent = "关闭";
    close.addEventListener("mousedown", (event) => event.stopPropagation());
    close.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      closeOverlay(img);
    });
    tools.appendChild(toggle);
    tools.appendChild(close);
    el.appendChild(tools);
    el.addEventListener("mousedown", (event) => event.stopPropagation());
    document.documentElement.appendChild(el);
    overlays.set(img, state);
    positionOverlay(img, state);
    return true;
  }

  function positionOverlay(img: HTMLImageElement, state: OverlayState): void {
    if (!img.isConnected) {
      state.el.remove();
      overlays.delete(img);
      return;
    }
    const rect = img.getBoundingClientRect();
    state.el.style.left = `${rect.left + window.scrollX}px`;
    state.el.style.top = `${rect.top + window.scrollY}px`;
    state.el.style.width = `${rect.width}px`;
    state.el.style.height = `${rect.height}px`;
  }

  function positionAllOverlays(): void {
    for (const [img, state] of [...overlays.entries()]) {
      positionOverlay(img, state);
    }
  }

  let positionRaf = 0;
  function schedulePosition(): void {
    if (positionRaf || !overlays.size) return;
    positionRaf = window.requestAnimationFrame(() => {
      positionRaf = 0;
      positionAllOverlays();
    });
  }
  window.addEventListener("scroll", schedulePosition, true);
  window.addEventListener("resize", schedulePosition);

  function closeOverlay(img?: HTMLImageElement): void {
    if (img) {
      const state = overlays.get(img);
      if (state) {
        state.el.remove();
        overlays.delete(img);
      }
      return;
    }
    for (const state of overlays.values()) state.el.remove();
    overlays.clear();
  }

  // ── 漫画站点：本页批量译本页图片 ──
  function mangaImages(): HTMLImageElement[] {
    if (!adapter || adapter.kind !== "manga") return [];
    const selector = adapter.imageSelector || "img";
    let list: HTMLImageElement[] = [];
    try {
      list = [...document.querySelectorAll<HTMLImageElement>(selector)];
    } catch {
      list = [];
    }
    if (!list.length) {
      list = [...document.querySelectorAll<HTMLImageElement>("img")].filter(isBigImage);
    }
    return list.filter((img) => img.isConnected && isBigImage(img)).slice(0, 24);
  }

  async function translateMangaPage(): Promise<void> {
    if (mangaBusy) return;
    const images = mangaImages();
    if (!images.length) {
      showPanel(null, "", "本页没有找到可翻译的漫画图片");
      return;
    }
    mangaBusy = true;
    const label = mangaBar?.querySelector<HTMLButtonElement>(".butler-manga-translate");
    let done = 0;
    try {
      for (const img of images) {
        if (!active()) break;
        if (label) label.textContent = `翻译中… ${done + 1}/${images.length}`;
        const url = img.currentSrc || img.src;
        if (!url) continue;
        const response = await requestImage(url, settings.target);
        if (response.ok && settings.imageOverlay && (response.regions || []).length) {
          drawOverlay(img, response);
          done += 1;
        }
      }
      if (label) label.textContent = done ? `已译 ${done} 张 ✓` : "译本页漫画";
      if (!done && label) showPanel(null, "", "本页图片未识别到可翻译的文字");
    } finally {
      mangaBusy = false;
      window.setTimeout(() => {
        if (label && !mangaBusy) label.textContent = "译本页漫画";
      }, 5000);
    }
  }

  function syncMangaBar(): void {
    const onMangaSite = Boolean(adapter && adapter.kind === "manga");
    if (!onMangaSite || !active()) {
      if (mangaBar) {
        mangaBar.remove();
        mangaBar = null;
      }
      return;
    }
    if (mangaBar) return;
    const bar = document.createElement("div");
    bar.className = "butler-manga-bar";
    bar.dataset.adapter = adapter?.id || "";
    const title = document.createElement("span");
    title.className = "butler-manga-title";
    title.textContent = `Butler 漫画 · ${adapter?.name || ""}`;
    const action = document.createElement("button");
    action.type = "button";
    action.className = "butler-manga-translate";
    action.textContent = "译本页漫画";
    action.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      void translateMangaPage();
    });
    bar.appendChild(title);
    bar.appendChild(action);
    document.documentElement.appendChild(bar);
    mangaBar = bar;
  }

  // ── 消息：右键菜单 / 弹窗 ──
  function findImageByUrl(url: string): HTMLImageElement | null {
    if (!url) return null;
    return (
      [...document.querySelectorAll<HTMLImageElement>("img")].find(
        (el) => el.currentSrc === url || el.src === url
      ) || null
    );
  }

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message) return undefined;
    if (message.type === "butler-image-translate") {
      const url = String(message.url || "");
      const img = findImageByUrl(url);
      if (!active()) {
        showPanel(img ? img.getBoundingClientRect() : null, "", "图片翻译已在设置中关闭");
        sendResponse({ ok: false, error: "图片翻译已关闭" });
        return true;
      }
      void translateImage(url, img);
      sendResponse({ ok: true });
      return true;
    }
    return undefined;
  });

  document.addEventListener("mousedown", (event) => {
    if (panel && !(event.target instanceof Element && event.target.closest(".butler-img-panel"))) {
      closePanel();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closePanel();
      removeButton();
      closeOverlay();
    }
  });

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
    if (changes.imageOverlay && !settings.imageOverlay) {
      closeOverlay();
    }
    if (!active()) {
      removeButton();
      closePanel();
      closeOverlay();
    }
    syncMangaBar();
  });

  ButlerShared.loadSettings().then((loaded) => {
    settings = loaded;
    siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
    adapter = ButlerShared.matchSiteAdapter(location.href);
    syncMangaBar();
    if (
      settings.mangaAuto &&
      !mangaAutoStarted &&
      adapter?.kind === "manga" &&
      active()
    ) {
      mangaAutoStarted = true;
      window.setTimeout(() => {
        if (active()) void translateMangaPage();
      }, 900);
    }
  });
})();
