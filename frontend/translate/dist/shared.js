"use strict";
/**
 * Butler Translate · 公共设置与协议类型
 *
 * 这是个**普通脚本**（不是 ES 模块）：content / subtitle / image / popup / options 在页面里按顺序加载，
 * background 用 `importScripts("shared.js")` 引入，所有入口共用同一份默认值与类型，
 * 但不需要打包器 —— 加载顺序由 manifest 与 HTML 保证。
 */
var ButlerShared;
(function (ButlerShared) {
    ButlerShared.DEFAULT_SETTINGS = {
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
    ButlerShared.STYLE_NAMES = [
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
    ButlerShared.STYLE_LABELS = {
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
    ButlerShared.SITE_RULE_LABELS = {
        auto: "总是自动翻译",
        never: "从不翻译",
        bilingual: "进入即双语对照",
        translated: "进入即仅译文",
    };
    function loadSettings() {
        return new Promise((resolve) => {
            chrome.storage.sync.get(ButlerShared.DEFAULT_SETTINGS, (value) => {
                const merged = { ...ButlerShared.DEFAULT_SETTINGS, ...value };
                if (!Array.isArray(merged.siteRules))
                    merged.siteRules = [];
                resolve(merged);
            });
        });
    }
    ButlerShared.loadSettings = loadSettings;
    function saveSettings(patch) {
        return new Promise((resolve) => {
            chrome.storage.sync.set(patch, () => resolve());
        });
    }
    ButlerShared.saveSettings = saveSettings;
    // ── 网站规则匹配 ──
    function escapeRegExp(text) {
        return text.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
    }
    /** 把通俗通配写法转成正则：`*` 任意串；裸域名自动匹配子域 + 任意路径。 */
    function globToRegExp(pattern) {
        let source = String(pattern || "").trim();
        if (!source)
            return /$^/;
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
    ButlerShared.globToRegExp = globToRegExp;
    function ruleMatches(pattern, url) {
        try {
            const re = globToRegExp(pattern);
            if (re.test(url))
                return true;
            // `*://host/*` 这种不写端口的规则也要匹配 host:port（本地调试、非默认端口站点）
            if (re.test(url.replace(/^(https?:\/\/[^\/:]+):\d+/, "$1")))
                return true;
        }
        catch {
            /* 非法式不匹配 */
        }
        // 也允许写成不含协议的域名片段：example.com/path
        try {
            const parsed = new URL(url);
            const bare = String(pattern || "").replace(/^\*:\/\//, "").replace(/^\*\./, "");
            if (bare && parsed.hostname.toLowerCase().endsWith(bare.split("/")[0].toLowerCase())) {
                if (!bare.includes("/") ||
                    parsed.pathname.startsWith("/" + bare.split("/").slice(1).join("/"))) {
                    return true;
                }
            }
        }
        catch {
            /* ignore */
        }
        return false;
    }
    ButlerShared.ruleMatches = ruleMatches;
    function matchSiteRule(rules, url) {
        if (!Array.isArray(rules))
            return null;
        for (const rule of rules) {
            if (rule && rule.pattern && ruleMatches(rule.pattern, url))
                return rule;
        }
        return null;
    }
    ButlerShared.matchSiteRule = matchSiteRule;
    /** 给当前标签页生成一条尽量通用的规则式：*://*.example.com/* （IP/localhost 用 *://host/*）。 */
    function sitePatternFor(url) {
        try {
            const parsed = new URL(url);
            const host = parsed.hostname;
            if (/^[\d.]+$/.test(host) || host === "localhost" || host.includes(":")) {
                return `${parsed.protocol}//${parsed.host}/*`;
            }
            return `*://*.${host}/*`;
        }
        catch {
            return "";
        }
    }
    ButlerShared.sitePatternFor = sitePatternFor;
    // ── 段落语言判定：已是目标语言的段落不再送翻 ──
    function looksLikeTargetLang(text, target) {
        const sample = (text || "").slice(0, 400);
        if (!sample.trim())
            return false;
        const t = (target || "").toLowerCase();
        const count = (re) => (sample.match(re) || []).length;
        const latin = count(/[A-Za-z]/g);
        const cjk = count(/[\u4e00-\u9fff]/g);
        const kana = count(/[\u3040-\u30ff]/g);
        const hangul = count(/[\uac00-\ud7af]/g);
        const cyrillic = count(/[\u0400-\u04ff]/g);
        const letters = latin + cjk + kana + hangul + cyrillic;
        if (letters < 4)
            return false;
        if (t.startsWith("zh"))
            return cjk / letters > 0.35 && latin / letters < 0.5;
        if (t.startsWith("ja"))
            return (kana + cjk) / letters > 0.4;
        if (t.startsWith("ko"))
            return hangul / letters > 0.35;
        if (t.startsWith("ru"))
            return cyrillic / letters > 0.45;
        if (t.startsWith("en"))
            return latin / letters > 0.8 && cjk / letters < 0.05;
        return false;
    }
    ButlerShared.looksLikeTargetLang = looksLikeTargetLang;
    /** 扩展页（options / popup / pdf）通过后台走同一套 WS 的便捷封装。 */
    function rpcCall(action, payload = {}) {
        return new Promise((resolve, reject) => {
            try {
                chrome.runtime.sendMessage({ type: "butler-rpc", action, payload }, (response) => {
                    const lastError = chrome.runtime.lastError;
                    if (lastError) {
                        reject(new Error(lastError.message || "后台连接失败"));
                        return;
                    }
                    if (!response) {
                        reject(new Error("后台无响应（请确认扩展 service worker 已启动）"));
                        return;
                    }
                    if (response.ok)
                        resolve(response.data);
                    else
                        reject(new Error(response.error || "请求失败"));
                });
            }
            catch (error) {
                reject(error instanceof Error ? error : new Error(String(error)));
            }
        });
    }
    ButlerShared.rpcCall = rpcCall;
})(ButlerShared || (ButlerShared = {}));
