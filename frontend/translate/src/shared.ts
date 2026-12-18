/**
 * Butler Translate · 公共设置与协议类型
 *
 * 这是个**普通脚本**（不是 ES 模块）：content / popup / options 在页面里按顺序加载，
 * background 用 `importScripts("shared.js")` 引入，四个入口共用同一份默认值与类型，
 * 但不需要打包器 —— 加载顺序由 manifest 与 HTML 保证。
 */

namespace ButlerShared {
  export type Mode = "off" | "bilingual" | "translated";
  export type StyleName = "minimal" | "border" | "underline" | "card";
  export type DisplayMode = "always" | "hover";
  export type Scope = "smart" | "page";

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
  };

  export const STYLE_NAMES: StyleName[] = ["minimal", "border", "underline", "card"];

  export function loadSettings(): Promise<Settings> {
    return new Promise((resolve) => {
      chrome.storage.sync.get(DEFAULT_SETTINGS as unknown as Record<string, unknown>, (value) => {
        resolve({ ...DEFAULT_SETTINGS, ...(value as Partial<Settings>) });
      });
    });
  }

  export function saveSettings(patch: Partial<Settings>): Promise<void> {
    return chrome.storage.sync.set(patch);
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
    terms?: string[];
  }

  export type RpcAction = "translate.batch" | "translate.text" | "translate.begin";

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
  }

  /** content script 里给节点挂的临时字段 */
  export interface ButlerNode extends HTMLElement {
    __butlerTokens?: string[];
  }
}
