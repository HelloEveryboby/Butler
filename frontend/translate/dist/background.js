"use strict";
/**
 * Butler Translate · 后台 service worker
 *
 * 职责：
 *   1. 维护到本地 Butler 翻译后端（ws://127.0.0.1:8765）的 WebSocket；
 *   2. 把 content script 的长连接 RPC 与扩展页面（popup/options/PDF）的一次性 RPC
 *      转成协议消息，按 id 配对返回；
 *   3. 右键菜单（翻译选中文本 / 翻译图片 / PDF 双语阅读）、快捷键、进度角标；
 *   4. 图片翻译的下载与 base64 编码（扩展权限抓图，规避内容脚本跨域限制）。
 *
 * 翻译本身（缓存、术语表、文档上下文、可信度门禁）全在后端，扩展不重复实现。
 */
// Chrome MV3 service worker 用 importScripts；Firefox 的 MV3 事件页由 manifest 按顺序加载两个脚本，
// 此时 importScripts 不存在，不能直接调用。
if (typeof importScripts === "function") {
    importScripts("shared.js");
}
let socket = null;
let connecting = null;
let seq = 0;
const pending = new Map();
function getSettings() {
    return ButlerShared.loadSettings();
}
function rejectAll(reason) {
    for (const waiter of pending.values())
        waiter.reject(new Error(reason));
    pending.clear();
}
/** 建立（或复用）WebSocket；失败时给出能直接照做的提示。 */
async function connect() {
    if (socket && socket.readyState === WebSocket.OPEN)
        return socket;
    if (connecting)
        return connecting;
    const { wsUrl } = await getSettings();
    connecting = new Promise((resolve, reject) => {
        let ws;
        try {
            ws = new WebSocket(wsUrl);
        }
        catch {
            connecting = null;
            reject(new Error(`地址无效：${wsUrl}`));
            return;
        }
        const timer = setTimeout(() => {
            try {
                ws.close();
            }
            catch {
                /* ignore */
            }
            connecting = null;
            reject(new Error(`连接超时：${wsUrl}`));
        }, 4000);
        ws.onopen = () => {
            clearTimeout(timer);
            socket = ws;
            connecting = null;
            resolve(ws);
        };
        ws.onerror = () => {
            clearTimeout(timer);
            connecting = null;
            try {
                ws.close();
            }
            catch {
                /* ignore */
            }
            reject(new Error(`连不上 ${wsUrl}。请先在本机启动翻译后端：python -m package.document.translate_system.cli serve`));
        };
        ws.onclose = () => {
            if (socket === ws)
                socket = null;
            rejectAll("与翻译后端的连接已断开");
        };
        ws.onmessage = (event) => {
            let message;
            try {
                message = JSON.parse(event.data);
            }
            catch {
                return;
            }
            const id = message?.payload?.id;
            if (!id)
                return;
            const waiter = pending.get(id);
            if (!waiter)
                return;
            pending.delete(id);
            const action = String(message.action || "");
            if (action.endsWith(".error")) {
                waiter.reject(new Error(message.payload?.error || message.payload?.message || "翻译失败"));
            }
            else {
                waiter.resolve(message.payload);
            }
        };
    });
    return connecting;
}
/** 发一条协议消息并等结果（默认 3 分钟，够长文批次）。 */
async function rpc(action, payload, timeoutMs = 180000) {
    const ws = await connect();
    const id = `${action}-${Date.now()}-${++seq}`;
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
            pending.delete(id);
            reject(new Error("请求超时"));
        }, timeoutMs);
        pending.set(id, {
            resolve: (value) => {
                clearTimeout(timer);
                resolve(value);
            },
            reject: (error) => {
                clearTimeout(timer);
                reject(error);
            },
        });
        ws.send(JSON.stringify({ action, payload: { ...payload, id } }));
    });
}
// ── content script 的长连接：翻译期间保活 service worker ──
chrome.runtime.onConnect.addListener((port) => {
    if (port.name !== "butler-translate")
        return;
    port.onMessage.addListener(async (message) => {
        if (!message || message.type !== "rpc")
            return;
        try {
            const data = await rpc(message.action, (message.payload || {}));
            const response = {
                type: "rpc-result",
                id: message.id,
                ok: true,
                data,
            };
            port.postMessage(response);
        }
        catch (error) {
            const response = {
                type: "rpc-result",
                id: message.id,
                ok: false,
                error: String((error instanceof Error && error.message) || error),
            };
            port.postMessage(response);
        }
    });
});
// ── 图片翻译：扩展后台抓图（拥有 host_permissions，不受页面 CORS 限制） ──
function arrayBufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    const chunk = 0x8000;
    let binary = "";
    for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
}
async function translateImageUrl(rawUrl, to) {
    const url = String(rawUrl || "").trim();
    if (!/^(https?:|data:image\/)/i.test(url)) {
        return { ok: false, error: "仅支持 http(s) 或 data 图片地址" };
    }
    try {
        let buffer;
        if (url.startsWith("data:")) {
            const comma = url.indexOf(",");
            const meta = url.slice(5, comma);
            const body = url.slice(comma + 1);
            if (!meta.includes(";base64"))
                return { ok: false, error: "仅支持 base64 data 图片" };
            const binary = atob(body);
            const bytes = new Uint8Array(binary.length);
            for (let i = 0; i < binary.length; i += 1)
                bytes[i] = binary.charCodeAt(i);
            buffer = bytes.buffer;
        }
        else {
            const response = await fetch(url);
            if (!response.ok)
                return { ok: false, error: `图片下载失败（HTTP ${response.status}）` };
            buffer = await response.arrayBuffer();
        }
        if (!buffer.byteLength)
            return { ok: false, error: "图片内容为空" };
        if (buffer.byteLength > 12 * 1024 * 1024) {
            return { ok: false, error: "图片过大（超过 12MB），请截图后再翻译" };
        }
        const data = (await rpc("translate.image", { base64: arrayBufferToBase64(buffer), to: to || "zh-CN", from: "auto" }, 180000));
        return {
            ok: true,
            text: data?.text || "",
            translated: data?.translated || "",
            regions: data?.regions || [],
            width: data?.width || 0,
            height: data?.height || 0,
        };
    }
    catch (error) {
        return { ok: false, error: String((error instanceof Error && error.message) || error) };
    }
}
// ── 一次性 RPC（popup / options / PDF 页面用）与进度角标 ──
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (!message)
        return undefined;
    if (message.type === "butler-rpc") {
        rpc(message.action || "", message.payload || {})
            .then((data) => sendResponse({ ok: true, data }))
            .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
        return true;
    }
    if (message.type === "butler-image-translate-url") {
        translateImageUrl(message.url || "", message.to || "zh-CN").then((outcome) => sendResponse(outcome));
        return true;
    }
    // 进度角标画在发消息的那个标签页上（content script 拿不到自己的 tabId）
    const tabId = sender?.tab?.id || message.tabId;
    if (!tabId)
        return undefined;
    if (message.type === "progress") {
        const done = message.done || 0;
        const total = message.total || 0;
        const text = total ? `${Math.min(99, Math.round((done / total) * 100))}%` : "";
        chrome.action.setBadgeBackgroundColor({ color: "#3B6CF6" });
        chrome.action.setBadgeText({ tabId, text });
    }
    if (message.type === "clear-progress") {
        chrome.action.setBadgeText({ tabId, text: "" });
    }
    return undefined;
});
// ── 快捷键：Alt+T / Alt+W / Alt+S / Alt+I ──
chrome.commands.onCommand.addListener(async (command) => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.id)
        return;
    const settings = await getSettings();
    if (command === "toggle-translate") {
        const next = settings.mode === "off" ? "bilingual" : "off";
        await ButlerShared.saveSettings({ mode: next });
    }
    else if (command === "toggle-display") {
        // 双语 ↔ 仅译文；关着的时候顺手打开
        const next = settings.mode === "bilingual" ? "translated" : "bilingual";
        await ButlerShared.saveSettings({ mode: next });
    }
    else if (command === "toggle-hover") {
        const next = settings.displayMode === "hover" ? "always" : "hover";
        await ButlerShared.saveSettings({ displayMode: next });
    }
    else if (command === "translate-input") {
        chrome.tabs.sendMessage(tab.id, { type: "butler-translate-input" }).catch(() => {
            /* 当前页不可注入时忽略 */
        });
        return;
    }
    else if (command === "toggle-subtitle") {
        chrome.tabs.sendMessage(tab.id, { type: "butler-subtitle-toggle" }).catch(() => {
            /* 没有字幕脚本的页面忽略 */
        });
        return;
    }
    else if (command === "toggle-meeting") {
        chrome.tabs
            .sendMessage(tab.id, { type: "butler-meeting-toggle" })
            .then((response) => {
            // 会议同传只注入支持站点；其它页面给出提示角标
            if (!response)
                chrome.action.setBadgeText({ tabId: tab.id, text: "" }).catch(() => { });
        })
            .catch(() => {
            chrome.action.setBadgeText({ tabId: tab.id, text: "" }).catch(() => { });
        });
        return;
    }
    else {
        return;
    }
    chrome.tabs.sendMessage(tab.id, { type: "butler-mode-changed" }).catch(() => {
        /* 当前页没注入 content script（chrome:// 等）就忽略 */
    });
});
// ── 右键菜单 ──
function openPdfReader(url) {
    const target = chrome.runtime.getURL("pdf.html") + (url ? `?file=${encodeURIComponent(url)}` : "");
    chrome.tabs.create({ url: target });
}
chrome.runtime.onInstalled.addListener(() => {
    chrome.contextMenus.removeAll(() => {
        chrome.contextMenus.create({
            id: "butler-translate-selection",
            title: "用 Butler 翻译选中文本",
            contexts: ["selection"],
        });
        chrome.contextMenus.create({
            id: "butler-translate-image",
            title: "用 Butler 翻译图片（本地 OCR）",
            contexts: ["image"],
        });
        chrome.contextMenus.create({
            id: "butler-open-pdf",
            title: "用 Butler PDF 双语阅读打开",
            contexts: ["page", "link"],
        });
    });
});
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
    if (info.menuItemId === "butler-translate-selection") {
        if (!tab || !tab.id)
            return;
        const target = (await getSettings()).target;
        try {
            const data = (await rpc("translate.text", {
                text: info.selectionText || "",
                to: target,
            }));
            chrome.tabs.sendMessage(tab.id, {
                type: "butler-selection-result",
                source: info.selectionText || "",
                translated: data?.translated || "",
            });
        }
        catch (error) {
            chrome.tabs.sendMessage(tab.id, {
                type: "butler-selection-result",
                source: info.selectionText || "",
                error: String((error?.message || error)),
            });
        }
        return;
    }
    if (info.menuItemId === "butler-translate-image") {
        if (!tab || !tab.id)
            return;
        chrome.tabs
            .sendMessage(tab.id, { type: "butler-image-translate", url: info.srcUrl || "" })
            .catch(() => {
            /* 非 http 页面没有图片脚本 */
        });
        return;
    }
    if (info.menuItemId === "butler-open-pdf") {
        const url = info.linkUrl || info.pageUrl || tab?.url || "";
        openPdfReader(url);
    }
});
