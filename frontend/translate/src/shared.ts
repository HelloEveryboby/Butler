/**
 * Butler Translate · 公共设置与协议类型
 *
 * 这是个**普通脚本**（不是 ES 模块）：content / subtitle / image / popup / options 在页面里按顺序加载，
 * background 用 `importScripts("shared.js")` 引入，所有入口共用同一份默认值与类型，
 * 但不需要打包器 —— 加载顺序由 manifest 与 HTML 保证。
 */

namespace ButlerShared {
  export type Mode = "off" | "bilingual" | "translated";
  export type Position = "below" | "above";
  /** 译文样式：覆盖沉浸式翻译全部 24 种语义，并保留 v0.3 的旧样式名做兼容 */
  export type StyleName =
    | "minimal"
    | "border"
    | "underline"
    | "card"
    | "highlight"
    | "dashed"
    | "dotted"
    | "solid-border"
    | "background"
    | "grey"
    | "weakening"
    | "italic"
    | "bold"
    | "marker"
    | "marker2"
    | "blockquote"
    | "paper"
    | "dividing"
    | "blur"
    | "none"
    | "opacity"
    | "dashed-border"
    | "thin-dashed"
    | "wavy"
    | "native-underline"
    | "native-dashed"
    | "native-dotted";
  export type DisplayMode = "always" | "hover";
  export type Scope = "smart" | "page";
  export type InputMode = "replace" | "bilingual";
  export type SubtitleMode = "dual" | "translated";
  export type SubtitleOrder = "source-first" | "translation-first";
  export type SiteRuleAction = "auto" | "never" | "bilingual" | "translated";

  export interface SiteRule {
    /** 网址匹配式：支持 * 通配（如 *://*.example.com/*），也可只写域名 example.com */
    pattern: string;
    action: SiteRuleAction;
  }

  export interface Settings {
    /** 本地 Butler 翻译后端 */
    wsUrl: string;
    /** 目标语言，如 zh-CN */
    target: string;
    /** 太短的块不翻（按钮、标签） */
    minChars: number;
    /** 单批最多多少字符，控制一次模型调用的规模 */
    maxBatchChars: number;
    /** 打开网页就自动翻（且页面语言与目标语言不同） */
    auto: boolean;
    mode: Mode;
    /** 翻译前先让后端抽一次术语，保证全文译名一致 */
    context: boolean;
    style: StyleName;
    /** 译文字号相对原文的倍数 */
    fontScale: number;
    displayMode: DisplayMode;
    scope: Scope;
    /** 译文在原文下方（below）还是上方（above） */
    position: Position;
    /** 划词即译：选中文本后自动弹气泡（否则仅右键菜单触发） */
    selectionAuto: boolean;
    /** 按住 Alt 悬停某段 → 即时显示该段译文（无需求开启整页翻译） */
    hoverKey: boolean;
    /** 网页右下角浮球：一键开关本页翻译 */
    floatingBall: boolean;
    /** 输入框翻译结果的呈现方式：替换原文 / 保留原文并追加译文 */
    inputMode: InputMode;
    /** 输入框停顿后弹出实时译文浮窗（不自动改原文，点按钮替换/双语） */
    inputFloat: boolean;
    /** 视频字幕双语翻译（YouTube / B站 / 适配站点 / 原生 <video>） */
    subtitleEnabled: boolean;
    subtitleAuto: boolean;
    subtitleMode: SubtitleMode;
    subtitleOrder: SubtitleOrder;
    subtitleFontSize: number;
    /** 字幕学习模式：译文模糊，悬停才看清 */
    subtitleLearning: boolean;
    /** 图片 / 漫画 OCR 翻译入口 */
    imageEnabled: boolean;
    imageHoverButton: boolean;
    /** 图片翻译后原位覆盖重绘（漫画气泡级覆盖：擦除原文区域 + 写入译文） */
    imageOverlay: boolean;
    /** 漫画适配站点进入后自动译本页图片 */
    mangaAuto: boolean;
    /** 会议同传：捕获 Google Meet / Zoom Web / Teams 等页面的实时字幕并翻译 */
    meetingEnabled: boolean;
    meetingAuto: boolean;
    meetingShowSource: boolean;
    meetingFontSize: number;
    /** 扫描件 PDF 自动 OCR（文字层为空时逐页走图片 OCR） */
    pdfOcr: boolean;
    /** 自定义 CSS（追加到页面） */
    customCss: string;
    /** 不翻译的选择器（CSS selector，逗号分隔） */
    excludeSelectors: string;
    /** 网站级规则：首条命中的生效 */
    siteRules: SiteRule[];
  }

  export const DEFAULT_SETTINGS: Settings = {
    wsUrl: "ws://127.0.0.1:8765",
    target: "zh-CN",
    minChars: 8,
    maxBatchChars: 1200,
    auto: false,
    mode: "off",
    context: true,
    style: "minimal",
    fontScale: 1,
    displayMode: "always",
    scope: "smart",
    position: "below",
    selectionAuto: true,
    hoverKey: true,
    floatingBall: true,
    inputMode: "replace",
    inputFloat: true,
    subtitleEnabled: true,
    subtitleAuto: true,
    subtitleMode: "dual",
    subtitleOrder: "source-first",
    subtitleFontSize: 22,
    subtitleLearning: false,
    imageEnabled: true,
    imageHoverButton: true,
    imageOverlay: true,
    mangaAuto: false,
    meetingEnabled: true,
    meetingAuto: true,
    meetingShowSource: true,
    meetingFontSize: 20,
    pdfOcr: true,
    customCss: "",
    excludeSelectors: "",
    siteRules: [],
  };

  export const STYLE_NAMES: StyleName[] = [
    "minimal",
    "none",
    "border",
    "underline",
    "thin-dashed",
    "wavy",
    "dashed",
    "dotted",
    "native-underline",
    "native-dashed",
    "native-dotted",
    "card",
    "highlight",
    "solid-border",
    "dashed-border",
    "background",
    "grey",
    "weakening",
    "opacity",
    "italic",
    "bold",
    "marker",
    "marker2",
    "blockquote",
    "paper",
    "dividing",
    "blur",
  ];

  export const STYLE_LABELS: Record<StyleName, string> = {
    minimal: "简洁：无边框，字色略淡",
    none: "无：不附加任何样式",
    border: "左侧细线",
    underline: "直线下划线",
    "thin-dashed": "细虚线下划线",
    wavy: "波浪线",
    dashed: "虚线下划线（批注感）",
    dotted: "点状下划线",
    "native-underline": "系统自带直线下划线",
    "native-dashed": "系统自带虚线下划线",
    "native-dotted": "系统自带点状下划线",
    card: "浅底色块",
    highlight: "高亮：荧光底色",
    "solid-border": "实线边框",
    "dashed-border": "虚线边框",
    background: "背景色",
    grey: "黑灰色：弱化颜色",
    weakening: "弱化：整体变淡",
    opacity: "透明效果",
    italic: "斜体",
    bold: "加粗",
    marker: "马克笔：斜向笔触",
    marker2: "马克笔 2：宽笔触荧光",
    blockquote: "引用样式",
    paper: "白纸阴影效果",
    dividing: "分割线",
    blur: "模糊效果（学习模式，悬停看清）",
  };

  export const SITE_RULE_LABELS: Record<SiteRuleAction, string> = {
    auto: "总是自动翻译",
    never: "从不翻译",
    bilingual: "进入即双语对照",
    translated: "进入即仅译文",
  };

  export function loadSettings(): Promise<Settings> {
    return new Promise((resolve) => {
      chrome.storage.sync.get(DEFAULT_SETTINGS as unknown as Record<string, unknown>, (value) => {
        const merged = { ...DEFAULT_SETTINGS, ...(value as Partial<Settings>) };
        if (!Array.isArray(merged.siteRules)) merged.siteRules = [];
        resolve(merged);
      });
    });
  }

  export function saveSettings(patch: Partial<Settings>): Promise<void> {
    return new Promise((resolve) => {
      chrome.storage.sync.set(patch, () => resolve());
    });
  }

  // ── 网站规则匹配 ──
  function escapeRegExp(text: string): string {
    return text.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
  }

  /** 把通俗通配写法转成正则：`*` 任意串；裸域名自动匹配子域 + 任意路径。 */
  export function globToRegExp(pattern: string): RegExp {
    let source = String(pattern || "").trim();
    if (!source) return /$^/;
    if (!/[:/]/.test(source)) {
      source = `*://*.${source.replace(/^\*\./, "")}/*`;
    }
    if (!source.includes("://") && !source.startsWith("*")) {
      source = `*://${source}`;
    }
    const body = source
      .split("*")
      .map((part) => escapeRegExp(part))
      .join(".*");
    return new RegExp(`^${body}$`, "i");
  }

  export function ruleMatches(pattern: string, url: string): boolean {
    try {
      const re = globToRegExp(pattern);
      if (re.test(url)) return true;
      // `*://host/*` 这种不写端口的规则也要匹配 host:port（本地调试、非默认端口站点）
      if (re.test(url.replace(/^(https?:\/\/[^\/:]+):\d+/, "$1"))) return true;
    } catch {
      /* 非法式不匹配 */
    }
    // 也允许写成不含协议的域名片段：example.com/path
    try {
      const parsed = new URL(url);
      const bare = String(pattern || "").replace(/^\*:\/\//, "").replace(/^\*\./, "");
      if (bare && parsed.hostname.toLowerCase().endsWith(bare.split("/")[0].toLowerCase())) {
        if (
          !bare.includes("/") ||
          parsed.pathname.startsWith("/" + bare.split("/").slice(1).join("/"))
        ) {
          return true;
        }
      }
    } catch {
      /* ignore */
    }
    return false;
  }

  export function matchSiteRule(rules: SiteRule[] | undefined, url: string): SiteRule | null {
    if (!Array.isArray(rules)) return null;
    for (const rule of rules) {
      if (rule && rule.pattern && ruleMatches(rule.pattern, url)) return rule;
    }
    return null;
  }

  /** 给当前标签页生成一条尽量通用的规则式：*://*.example.com/* （IP/localhost 用 *://host/*）。 */
  export function sitePatternFor(url: string): string {
    try {
      const parsed = new URL(url);
      const host = parsed.hostname;
      if (/^[\d.]+$/.test(host) || host === "localhost" || host.includes(":")) {
        return `${parsed.protocol}//${parsed.host}/*`;
      }
      return `*://*.${host}/*`;
    } catch {
      return "";
    }
  }

  // ── 段落语言判定：已是目标语言的段落不再送翻 ──
  export function looksLikeTargetLang(text: string, target: string): boolean {
    const sample = (text || "").slice(0, 400);
    if (!sample.trim()) return false;
    const t = (target || "").toLowerCase();
    const count = (re: RegExp) => (sample.match(re) || []).length;
    const latin = count(/[A-Za-z]/g);
    const cjk = count(/[\u4e00-\u9fff]/g);
    const kana = count(/[\u3040-\u30ff]/g);
    const hangul = count(/[\uac00-\ud7af]/g);
    const cyrillic = count(/[\u0400-\u04ff]/g);
    const letters = latin + cjk + kana + hangul + cyrillic;
    if (letters < 4) return false;
    if (t.startsWith("zh")) return cjk / letters > 0.35 && latin / letters < 0.5;
    if (t.startsWith("ja")) return (kana + cjk) / letters > 0.4;
    if (t.startsWith("ko")) return hangul / letters > 0.35;
    if (t.startsWith("ru")) return cyrillic / letters > 0.45;
    if (t.startsWith("en")) return latin / letters > 0.8 && cjk / letters < 0.05;
    return false;
  }

  // ── 后端协议（与 package/document/translate_system/server.py 对齐）──
  export interface BatchPayload {
    texts: string[];
    to: string;
    from?: string;
  }

  export interface BatchResult {
    translations?: string[];
  }

  export interface TextPayload {
    text: string;
    to: string;
    from?: string;
  }

  export interface TextResult {
    translated?: string;
  }

  export interface BeginPayload {
    text: string;
    to: string;
  }

  export interface BeginResult {
    terms?: Array<{ source?: string; target?: string } | string>;
  }

  export interface ImageBBox {
    x0: number;
    y0: number;
    x1: number;
    y1: number;
  }

  export interface ImageRegion {
    source: string;
    translated: string;
    bbox: ImageBBox;
    confidence?: number;
  }

  export interface ImageTranslateResult {
    text?: string;
    translated?: string;
    regions?: ImageRegion[];
    width?: number;
    height?: number;
  }

  export type RpcAction =
    | "translate.batch"
    | "translate.text"
    | "translate.begin"
    | "translate.image"
    | "export.pdf"
    | "export.document"
    | "glossary.list"
    | "glossary.add"
    | "glossary.remove"
    | "history.list"
    | "providers.list"
    | "providers.select"
    | "preset.list"
    | "preset.select";

  // ── content ↔ background ↔ popup 的消息 ──
  export interface RpcRequest {
    type: "rpc";
    id: string;
    action: RpcAction;
    payload: unknown;
  }

  export interface RpcResponse {
    type: "rpc-result";
    id: string;
    ok: boolean;
    data?: unknown;
    error?: string;
  }

  export interface ProgressStats {
    seen: number;
    done: number;
    failed: number;
  }

  export interface ProgressMessage {
    type: "progress";
    done: number;
    total: number;
  }

  export interface StatusResponse {
    running: boolean;
    mode: Mode;
    stats: ProgressStats;
    supported: boolean;
    siteRule?: SiteRule | null;
    subtitle?: boolean;
  }

  /** content script 里给节点挂的临时字段 */
  export interface ButlerNode extends HTMLElement {
    __butlerTokens?: string[];
  }

  /** 扩展页（options / popup / pdf）通过后台走同一套 WS 的便捷封装。 */
  export function rpcCall<T = unknown>(
    action: RpcAction,
    payload: Record<string, unknown> = {}
  ): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      try {
        chrome.runtime.sendMessage(
          { type: "butler-rpc", action, payload },
          (response?: { ok?: boolean; data?: unknown; error?: string }) => {
            const lastError = chrome.runtime.lastError;
            if (lastError) {
              reject(new Error(lastError.message || "后台连接失败"));
              return;
            }
            if (!response) {
              reject(new Error("后台无响应（请确认扩展 service worker 已启动）"));
              return;
            }
            if (response.ok) resolve(response.data as T);
            else reject(new Error(response.error || "请求失败"));
          }
        );
      } catch (error) {
        reject(error instanceof Error ? error : new Error(String(error)));
      }
    });
  }
}
