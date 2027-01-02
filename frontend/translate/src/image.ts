/**
 * Butler Translate · 图片 / 漫画翻译入口
 *
 * 交互（对齐沉浸式翻译的图片翻译入口）：
 *   - 鼠标悬停在网页大图上，右上角浮出「译图」小按钮；点击 → 本地 OCR + 翻译 → 浮层给出译文；
 *   - 右键图片 →「用 Butler 翻译图片」同样生效（由 background 的右键菜单转发到本脚本）。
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
  let settings: Settings = { ...ButlerShared.DEFAULT_SETTINGS };
  let siteRule: ButlerShared.SiteRule | null = null;

  let button: HTMLButtonElement | null = null;
  let buttonTarget: HTMLImageElement | null = null;
  let hideButtonTimer = 0;
  let panel: HTMLDivElement | null = null;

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
    node.title = "Butler 图片翻译（本地 OCR）";
    node.style.left = `${rect.right + window.scrollX - 34}px`;
    node.style.top = `${rect.top + window.scrollY + 6}px`;
    node.addEventListener("mousedown", (event) => event.stopPropagation());
    node.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const url = img.currentSrc || img.src;
      removeButton();
      void translateImage(url, rect);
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

  // ── 结果浮层 ──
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
    let left = rect ? rect.right + scrollX - width : viewW + scrollX - width - 24;
    let top = rect ? rect.top + scrollY + 10 : window.innerHeight + scrollY - 240;
    left = Math.max(8 + scrollX, Math.min(left, viewW + scrollX - width - 8));
    top = Math.max(8 + scrollY, top);
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    panel = node;
  }

  interface ImageResult {
    ok?: boolean;
    text?: string;
    translated?: string;
    error?: string;
  }

  function translateImage(url: string, rect: DOMRect | null): void {
    if (!url) return;
    showPanel(rect, "", "", true);
    try {
      chrome.runtime.sendMessage(
        { type: "butler-image-translate-url", url, to: settings.target },
        (response?: ImageResult) => {
          const lastError = chrome.runtime.lastError;
          if (lastError || !response) {
            showPanel(rect, "", `图片翻译失败：${lastError?.message || "后台无响应"}`);
            return;
          }
          if (!response.ok) {
            showPanel(rect, "", `图片翻译失败：${response.error || "未知错误"}`);
            return;
          }
          showPanel(rect, response.text || "", response.translated || "（空）");
        }
      );
    } catch (error) {
      showPanel(rect, "", `图片翻译失败：${String((error as Error).message || error)}`);
    }
  }

  document.addEventListener("mousedown", (event) => {
    if (panel && !(event.target instanceof Element && event.target.closest(".butler-img-panel"))) {
      closePanel();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closePanel();
      removeButton();
    }
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message) return undefined;
    if (message.type === "butler-image-translate") {
      const url = String(message.url || "");
      let rect: DOMRect | null = null;
      if (url) {
        const img = [...document.querySelectorAll<HTMLImageElement>("img")].find(
          (el) => el.currentSrc === url || el.src === url
        );
        if (img) rect = img.getBoundingClientRect();
      }
      if (!active()) {
        showPanel(rect, "", "图片翻译已在设置中关闭");
        sendResponse({ ok: false, error: "图片翻译已关闭" });
        return true;
      }
      showPanel(rect, "", "", true);
      chrome.runtime.sendMessage(
        { type: "butler-image-translate-url", url, to: settings.target },
        (response?: ImageResult) => {
          const lastError = chrome.runtime.lastError;
          if (lastError || !response) {
            showPanel(rect, "", `图片翻译失败：${lastError?.message || "后台无响应"}`);
          } else if (!response.ok) {
            showPanel(rect, "", `图片翻译失败：${response.error || "未知错误"}`);
          } else {
            showPanel(rect, response.text || "", response.translated || "（空）");
          }
        }
      );
      sendResponse({ ok: true });
      return true;
    }
    return undefined;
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
    if (!active()) {
      removeButton();
      closePanel();
    }
  });

  ButlerShared.loadSettings().then((loaded) => {
    settings = loaded;
    siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
  });
})();
