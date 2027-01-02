/**
 * Butler PDF 双语阅读（扩展页）
 *
 * 用 pdf.js 把 PDF 每页画成 canvas，同时取文字层按「行 → 段落」聚成块；
 * 每块交给本地 Butler 后端 translate.batch 翻译，再按块的坐标铺一层与页面同色的译文块
 * （原文被精准盖住，译文按原位置排版；双语模式下附一行小字原文）。
 *
 * 这是独立扩展页：从弹窗「PDF 双语阅读」带 ?file=<url> 打开，或直接选本地文件 / 拖入窗口。
 */

import * as pdfjsLib from "./vendor/pdfjs/pdf.min.mjs";

pdfjsLib.GlobalWorkerOptions.workerSrc = chrome.runtime.getURL(
  "vendor/pdfjs/pdf.worker.min.mjs"
);

const pagesEl = document.getElementById("pages");
const statusEl = document.getElementById("status");
const fileInput = document.getElementById("file-input");
const modeSelect = document.getElementById("mode");
const pageInfo = document.getElementById("page-info");
const zoomInfo = document.getElementById("zoom-info");
const sourceName = document.getElementById("source-name");
const ocrToggle = document.getElementById("ocr-toggle");

const CMAP_URL = chrome.runtime.getURL("vendor/pdfjs/cmaps/");
const FONTS_URL = chrome.runtime.getURL("vendor/pdfjs/standard_fonts/");

let pdfDoc = null;
let settings = { ...ButlerShared.DEFAULT_SETTINGS };
let zoom = 1;
let records = [];
let observer = null;
let currentPage = 1;
let activeRenderToken = 0;
let ocrEnabled = true;

setStatus("打开一个 PDF：可在弹窗点「PDF 双语阅读」从当前标签页打开，或点左上角选择本地文件。");

function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("error", Boolean(isError));
}

function esc(text) {
  return String(text || "");
}

// ── 文字块提取 ──
function buildBlocks(items, viewport, scale) {
  const pieces = [];
  for (const item of items) {
    if (!item || typeof item.str !== "string" || !item.str.trim()) continue;
    const tx = pdfjsLib.Util.transform(viewport.transform, item.transform);
    const fontHeight = Math.max(4, Math.hypot(tx[2], tx[3]) || item.height * scale || 12);
    const x = tx[4];
    const baseline = tx[5];
    const width = Math.max(2, (item.width || 0) * scale);
    pieces.push({
      str: item.str,
      x,
      baseline,
      width,
      top: baseline - fontHeight,
      bottom: baseline + fontHeight * 0.2,
      height: fontHeight,
    });
  }
  pieces.sort((a, b) => a.baseline - b.baseline || a.x - b.x);

  // 1) 聚成行（同一基线、字号相近）
  const lines = [];
  for (const piece of pieces) {
    const last = lines[lines.length - 1];
    if (
      last &&
      Math.abs(piece.baseline - last.baseline) <= Math.max(1.5, last.height * 0.4) &&
      piece.height <= last.height * 1.35 &&
      piece.height >= last.height / 1.35
    ) {
      last.pieces.push(piece);
      last.height = Math.max(last.height, piece.height);
      last.baseline =
        (last.baseline * (last.pieces.length - 1) + piece.baseline) / last.pieces.length;
    } else {
      lines.push({
        baseline: piece.baseline,
        height: piece.height,
        pieces: [piece],
      });
    }
  }
  for (const line of lines) {
    line.pieces.sort((a, b) => a.x - b.x);
    let text = "";
    let cursor = null;
    for (const piece of line.pieces) {
      if (cursor !== null && piece.x - cursor > line.height * 0.22) text += " ";
      text += piece.str;
      cursor = piece.x + piece.width;
    }
    const xs = line.pieces.map((p) => p.x);
    const xr = line.pieces.map((p) => p.x + p.width);
    line.x1 = Math.min(...xs);
    line.x2 = Math.max(...xr);
    line.top = Math.min(...line.pieces.map((p) => p.top));
    line.bottom = Math.max(...line.pieces.map((p) => p.bottom));
    line.text = text.replace(/\s+/g, " ").trim();
  }
  lines.sort((a, b) => a.top - b.top || a.x1 - b.x1);

  // 2) 相邻行并成段落（同一栏、行距紧、上一行够长说明是折行）
  const pageWidth = viewport.width;
  const blocks = [];
  for (const line of lines) {
    if (!line.text) continue;
    const prev = blocks[blocks.length - 1];
    let merged = false;
    if (prev) {
      const prevLine = prev.lastLine;
      const gap = line.top - prevLine.bottom;
      const overlap =
        Math.min(prevLine.x2, line.x2) - Math.max(prevLine.x1, line.x1);
      const minWidth = Math.min(prevLine.x2 - prevLine.x1, line.x2 - line.x1) || 1;
      const sameSize = line.height <= prevLine.height * 1.25 && line.height >= prevLine.height / 1.25;
      const wrapped =
        prevLine.text.length >= 25 ||
        prevLine.x2 - prevLine.x1 > pageWidth * 0.55;
      if (gap > -line.height * 0.3 && gap < Math.max(prevLine.height, line.height) * 0.95 && overlap / minWidth > 0.35 && sameSize && wrapped) {
        prev.lines.push(line);
        prev.lastLine = line;
        prev.text = prev.lines.map((l) => l.text).join(" ");
        prev.x1 = Math.min(prev.x1, line.x1);
        prev.x2 = Math.max(prev.x2, line.x2);
        prev.top = Math.min(prev.top, line.top);
        prev.bottom = Math.max(prev.bottom, line.bottom);
        prev.height = prev.bottom - prev.top;
        merged = true;
      }
    }
    if (!merged) {
      blocks.push({
        lines: [line],
        lastLine: line,
        text: line.text,
        x1: line.x1,
        x2: line.x2,
        top: line.top,
        bottom: line.bottom,
        height: line.height,
        fontSize: line.height,
      });
    }
  }

  const result = [];
  for (const block of blocks) {
    const text = block.text.replace(/\s+/g, " ").trim();
    if (text.length < 4) continue;
    if (ButlerShared.looksLikeTargetLang(text, settings.target)) continue;
    // 纯符号/数字块没有翻译价值
    const letters = (text.match(/[A-Za-z\u00c0-\u024f\u0400-\u04ff\u4e00-\u9fff]/g) || []).length;
    if (letters < 3) continue;
    const left = Math.max(0, block.x1 - 1);
    const top = Math.max(0, block.top - 1);
    const width = Math.min(viewport.width - left, block.x2 - block.x1 + 2);
    const height = Math.max(block.fontSize, block.bottom - block.top + 2);
    result.push({
      text,
      left,
      top,
      width,
      height,
      fontSize: Math.min(28, Math.max(7, block.fontSize * 0.94)),
      translated: "",
      skip: false,
    });
  }
  return result;
}

// ── 背景取色：让译文块和纸面融为一体 ──
function sampleBackground(rec, block) {
  const dpr = rec.dpr || 1;
  const ctx = rec.ctx;
  if (!ctx) return { bg: "#ffffff", light: true };
  const canvas = rec.canvas;
  const points = [
    [block.left - 3, block.top + 2],
    [block.left + block.width + 3, block.top + 2],
    [block.left - 3, block.top + block.height - 2],
    [block.left + block.width + 3, block.top + block.height - 2],
    [block.left + block.width * 0.5, block.top - 3],
  ];
  let r = 0;
  let g = 0;
  let b = 0;
  let count = 0;
  for (const [cx, cy] of points) {
    const px = Math.round(cx * dpr);
    const py = Math.round(cy * dpr);
    if (px < 0 || py < 0 || px >= canvas.width || py >= canvas.height) continue;
    try {
      const data = ctx.getImageData(px, py, 1, 1).data;
      r += data[0];
      g += data[1];
      b += data[2];
      count += 1;
    } catch {
      /* 跨域画布读不到像素时退回白底 */
    }
  }
  if (!count) return { bg: "#ffffff", light: true };
  r = Math.round(r / count);
  g = Math.round(g / count);
  b = Math.round(b / count);
  const luminance = 0.299 * r + 0.587 * g + 0.114 * b;
  return { bg: `rgb(${r}, ${g}, ${b})`, light: luminance > 140 };
}

function removeOverlays(rec) {
  rec.el.querySelectorAll(".pdf-tr-block, .pdf-tr-loading").forEach((node) => node.remove());
}

function drawOverlays(rec) {
  removeOverlays(rec);
  if (!rec.blocks) return;
  const mode = modeSelect.value;
  for (const block of rec.blocks) {
    if (!block.translated || block.skip) continue;
    if (block.translated.trim() === block.text.trim()) continue;
    const node = document.createElement("div");
    node.className = "pdf-tr-block";
    node.style.left = `${block.left}px`;
    node.style.top = `${block.top}px`;
    node.style.width = `${block.width}px`;
    node.style.minHeight = `${block.height}px`;
    node.style.fontSize = `${block.fontSize}px`;

    const { bg, light } = sampleBackground(rec, block);
    node.style.background = bg;
    node.dataset.light = light ? "1" : "0";

    if (mode === "dual") {
      const orig = document.createElement("span");
      orig.className = "pdf-tr-orig";
      orig.textContent = block.text;
      node.appendChild(orig);
    }
    const target = document.createElement("span");
    target.className = "pdf-tr-target";
    target.textContent = block.translated;
    node.appendChild(target);
    rec.el.appendChild(node);
  }
}

// ── 翻译一页的文字块 ──
async function translateBlocks(rec, token) {
  if (!rec.blocks || !rec.blocks.length) return;
  const pending = rec.blocks.filter((block) => !block.requested && !block.skip);
  if (!pending.length) return;
  pending.forEach((block) => {
    block.requested = true;
  });

  const loading = document.createElement("div");
  loading.className = "pdf-tr-loading";
  loading.textContent = "翻译中…";
  loading.style.left = `${pending[0].left}px`;
  loading.style.top = `${pending[0].top}px`;
  rec.el.appendChild(loading);

  let index = 0;
  let doneBlocks = 0;
  while (index < pending.length) {
    if (token !== activeRenderToken) {
      loading.remove();
      return;
    }
    const batch = [];
    let chars = 0;
    while (index < pending.length && batch.length < 20) {
      const block = pending[index];
      if (chars + block.text.length > Math.max(400, settings.maxBatchChars) && batch.length) break;
      batch.push(block);
      chars += block.text.length;
      index += 1;
    }
    try {
      const data = await ButlerShared.rpcCall("translate.batch", {
        texts: batch.map((block) => block.text),
        to: settings.target,
        from: "auto",
      });
      const translations = data?.translations || [];
      batch.forEach((block, i) => {
        block.translated = String(translations[i] || "").trim();
      });
    } catch (error) {
      loading.remove();
      setStatus(`翻译失败：${String((error && error.message) || error)}`, true);
      return;
    }
    doneBlocks += batch.length;
    drawOverlays(rec);
    setStatus(`第 ${rec.num} 页：已翻译 ${Math.min(doneBlocks, pending.length)} / ${pending.length} 段`);
  }
  loading.remove();
}

// ── 扫描件 OCR：页面没有文字层时，把整页渲染图交给后端 translate.image ──
async function ocrPage(rec, token) {
  if (!ocrEnabled || !rec.canvas) return [];
  const canvas = rec.canvas;
  const maxDim = 1600;
  const factor = Math.min(1, maxDim / Math.max(canvas.width, canvas.height));
  let sourceCanvas = canvas;
  let scaledW = canvas.width;
  let scaledH = canvas.height;
  if (factor < 1) {
    const tmp = document.createElement("canvas");
    tmp.width = Math.max(1, Math.round(canvas.width * factor));
    tmp.height = Math.max(1, Math.round(canvas.height * factor));
    const tctx = tmp.getContext("2d");
    tctx.drawImage(canvas, 0, 0, tmp.width, tmp.height);
    sourceCanvas = tmp;
    scaledW = tmp.width;
    scaledH = tmp.height;
  }
  const dataUrl = sourceCanvas.toDataURL("image/jpeg", 0.86);
  let data;
  try {
    data = await ButlerShared.rpcCall("translate.image", {
      base64: dataUrl,
      to: settings.target,
      from: "auto",
    });
  } catch (error) {
    setStatus(
      `第 ${rec.num} 页：扫描件 OCR 失败：${String((error && error.message) || error)}`,
      true
    );
    return [];
  }
  if (token !== activeRenderToken) return [];
  const regions = Array.isArray(data && data.regions) ? data.regions : [];
  const ocrWidth = Number(data && data.width) || scaledW;
  const ocrHeight = Number(data && data.height) || scaledH;
  const fx = (rec.cssWidth || scaledW) / Math.max(1, ocrWidth);
  const fy = (rec.cssHeight || scaledH) / Math.max(1, ocrHeight);
  const blocks = [];
  for (const region of regions) {
    const source = String((region && region.source) || "").trim();
    const translated = String((region && region.translated) || "").trim();
    if (!source || !translated) continue;
    if (ButlerShared.looksLikeTargetLang(source, settings.target)) continue;
    const letters = (source.match(/[A-Za-z\u00c0-\u024f\u0400-\u04ff\u4e00-\u9fff]/g) || []).length;
    if (letters < 2) continue;
    const bbox = region.bbox || {};
    const x0 = Number(bbox.x0) || 0;
    const y0 = Number(bbox.y0) || 0;
    const x1 = Number(bbox.x1) || 0;
    const y1 = Number(bbox.y1) || 0;
    if (x1 <= x0 || y1 <= y0) continue;
    const left = Math.max(0, x0 * fx);
    const top = Math.max(0, y0 * fy);
    const width = Math.max(4, (x1 - x0) * fx);
    const height = Math.max(4, (y1 - y0) * fy);
    blocks.push({
      text: source,
      left,
      top,
      width,
      height,
      fontSize: Math.min(28, Math.max(7, height * 0.78)),
      translated,
      requested: true,
      skip: false,
      ocr: true,
    });
  }
  return blocks;
}

// ── 渲染一页 ──
const renderingPages = new Set();

async function renderPage(rec, token) {
  if (rec.rendered || renderingPages.has(rec.num) || token !== activeRenderToken) return;
  renderingPages.add(rec.num);
  try {
    const scale = rec.baseScale * zoom;
    const page = rec.page;
    const viewport = page.getViewport({ scale });
    const dpr = window.devicePixelRatio || 1;
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.floor(viewport.width * dpr));
    canvas.height = Math.max(1, Math.floor(viewport.height * dpr));
    canvas.style.width = `${viewport.width}px`;
    canvas.style.height = `${viewport.height}px`;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    await page.render({
      canvasContext: ctx,
      viewport: page.getViewport({ scale: scale * dpr }),
      transform: dpr !== 1 ? [1, 0, 0, 1, 0, 0] : null,
    }).promise;
    if (token !== activeRenderToken) return;
    rec.canvas = canvas;
    rec.ctx = ctx;
    rec.dpr = dpr;
    rec.cssWidth = viewport.width;
    rec.cssHeight = viewport.height;
    const placeholder = rec.el.querySelector(".pdf-placeholder");
    if (placeholder) placeholder.remove();
    rec.el.appendChild(canvas);
    rec.rendered = true;

    // 文本层坐标：与 CSS 像素对齐
    const textViewport = page.getViewport({ scale });
    const textContent = await page.getTextContent();
    rec.blocks = buildBlocks(textContent.items, textViewport, scale);
    if ((!rec.blocks || !rec.blocks.length) && ocrEnabled) {
      // 纯图片页（扫描件）：没有文字层 → 整页 OCR + 按坐标回填译文
      setStatus(`第 ${rec.num} 页没有文字层，正在做扫描件 OCR…`);
      const ocrBlocks = await ocrPage(rec, token);
      if (token !== activeRenderToken) return;
      rec.blocks = ocrBlocks;
      if (ocrBlocks.length) {
        rec.ocrUsed = true;
        setStatus(`第 ${rec.num} 页：扫描件 OCR 识别到 ${ocrBlocks.length} 段，已完成翻译`);
      } else {
        setStatus(`第 ${rec.num} 页：没有文字层，OCR 未识别到可翻译文字（请确认后端已安装 OCR 引擎）`);
      }
      drawOverlays(rec);
      return;
    }
    await translateBlocks(rec, token);
    drawOverlays(rec);
  } catch (error) {
    console.warn("[butler-pdf] 渲染失败", error);
    setStatus(`第 ${rec.num} 页渲染失败：${String((error && error.message) || error)}`, true);
  } finally {
    renderingPages.delete(rec.num);
  }
}

function updatePageIndicator() {
  if (!records.length) {
    pageInfo.textContent = "— / —";
    return;
  }
  pageInfo.textContent = `${currentPage} / ${records.length}`;
}

// ── 建立页面骨架（懒渲染） ──
async function buildPageShells(token) {
  if (observer) observer.disconnect();
  pagesEl.innerHTML = "";
  records = [];
  renderingPages.clear();
  const containerWidth = Math.min(window.innerWidth - 48, 980);
  const numPages = pdfDoc.numPages;
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const rec = records.find((item) => item.el === entry.target);
        if (rec) void renderPage(rec, token);
      }
    },
    { root: pagesEl, rootMargin: "600px 0px" }
  );

  for (let num = 1; num <= numPages; num += 1) {
    if (token !== activeRenderToken) return;
    const page = await pdfDoc.getPage(num);
    const base1 = page.getViewport({ scale: 1 });
    const baseScale = containerWidth / base1.width;
    const displayScale = baseScale * zoom;
    const viewport = page.getViewport({ scale: displayScale });
    const el = document.createElement("div");
    el.className = "pdf-page";
    el.dataset.page = String(num);
    el.style.width = `${viewport.width}px`;
    el.style.height = `${viewport.height}px`;
    const placeholder = document.createElement("div");
    placeholder.className = "pdf-placeholder";
    placeholder.textContent = `第 ${num} 页`;
    el.appendChild(placeholder);
    pagesEl.appendChild(el);
    const rec = { num, page, el, baseScale, rendered: false, blocks: null };
    records.push(rec);
    observer.observe(el);
  }
  currentPage = 1;
  updatePageIndicator();
}

async function loadPdfData(buffer, name) {
  const token = ++activeRenderToken;
  setStatus(`正在解析 ${name || "PDF"} …`);
  const oldDoc = pdfDoc;
  try {
    const task = pdfjsLib.getDocument({
      data: buffer,
      cMapUrl: CMAP_URL,
      cMapPacked: true,
      standardFontDataUrl: FONTS_URL,
      useSystemFonts: true,
    });
    const doc = await task.promise;
    if (token !== activeRenderToken) {
      void doc.destroy();
      return;
    }
    pdfDoc = doc;
    if (oldDoc) void oldDoc.destroy();
    sourceName.textContent = name ? `· ${name}` : "";
    zoom = 1;
    zoomInfo.textContent = "100%";
    await buildPageShells(token);
    if (token !== activeRenderToken) return;
    setStatus(`已载入：共 ${pdfDoc.numPages} 页。译文由本机 Butler 后端提供，可见的页面会按视口懒加载翻译。`);
  } catch (error) {
    setStatus(`打开 PDF 失败：${String((error && error.message) || error)}`, true);
  }
}

async function loadPdfUrl(url) {
  setStatus(`正在下载 ${url} …`);
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const buffer = await response.arrayBuffer();
    const name = decodeURIComponent(url.split("/").pop() || "document.pdf").split("?")[0];
    await loadPdfData(buffer, name);
  } catch (error) {
    setStatus(`下载 PDF 失败：${String((error && error.message) || error)}`, true);
  }
}

// ── 交互 ──
fileInput.addEventListener("change", async () => {
  const file = fileInput.files && fileInput.files[0];
  if (!file) return;
  const buffer = await file.arrayBuffer();
  await loadPdfData(buffer, file.name);
});

document.addEventListener("dragover", (event) => event.preventDefault());
document.addEventListener("drop", async (event) => {
  event.preventDefault();
  const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
  if (!file) return;
  if (!/pdf$/i.test(file.type) && !/\.pdf$/i.test(file.name)) {
    setStatus("请拖入 .pdf 文件。", true);
    return;
  }
  const buffer = await file.arrayBuffer();
  await loadPdfData(buffer, file.name);
});

zoomInfo.textContent = "100%";
document.getElementById("zoom-in").addEventListener("click", () => {
  zoom = Math.min(3, zoom + 0.15);
  zoomInfo.textContent = `${Math.round(zoom * 100)}%`;
  if (pdfDoc) {
    const token = ++activeRenderToken;
    void buildPageShells(token);
  }
});
document.getElementById("zoom-out").addEventListener("click", () => {
  zoom = Math.max(0.4, zoom - 0.15);
  zoomInfo.textContent = `${Math.round(zoom * 100)}%`;
  if (pdfDoc) {
    const token = ++activeRenderToken;
    void buildPageShells(token);
  }
});

function goToPage(delta) {
  if (!records.length) return;
  const next = Math.max(1, Math.min(records.length, currentPage + delta));
  currentPage = next;
  updatePageIndicator();
  const rec = records[next - 1];
  if (rec) rec.el.scrollIntoView({ block: "start", behavior: "smooth" });
}

document.getElementById("prev-page").addEventListener("click", () => goToPage(-1));
document.getElementById("next-page").addEventListener("click", () => goToPage(1));

pagesEl.addEventListener("scroll", () => {
  if (!records.length) return;
  const top = pagesEl.getBoundingClientRect().top + 80;
  let best = currentPage;
  let bestDist = Infinity;
  for (const rec of records) {
    const dist = Math.abs(rec.el.getBoundingClientRect().top - top);
    if (dist < bestDist) {
      bestDist = dist;
      best = rec.num;
    }
  }
  if (best !== currentPage) {
    currentPage = best;
    updatePageIndicator();
  }
});

modeSelect.addEventListener("change", () => {
  for (const rec of records) {
    if (rec.rendered) drawOverlays(rec);
  }
});

ocrToggle.addEventListener("change", () => {
  ocrEnabled = ocrToggle.checked;
  void ButlerShared.saveSettings({ pdfOcr: ocrEnabled });
});

// ── 启动：加载设置；若 URL 带 ?file= 直接打开 ──
ButlerShared.loadSettings().then((loaded) => {
  settings = loaded;
  ocrEnabled = settings.pdfOcr !== false;
  ocrToggle.checked = ocrEnabled;
  const params = new URLSearchParams(location.search);
  const file = params.get("file");
  if (file) {
    void loadPdfUrl(file);
  } else if (params.get("sample")) {
    // 便于自检：?sample=1 时从当前目录读取 sample.pdf（存在才打开）
    void loadPdfUrl(chrome.runtime.getURL("sample.pdf"));
  }
});
