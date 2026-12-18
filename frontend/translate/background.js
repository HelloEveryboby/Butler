/**
 * Butler Translate · 后台 service worker
 *
 * 职责只有三件：
 *   1. 维护到本地 Butler 翻译后端（ws://127.0.0.1:8765）的 WebSocket；
 *   2. 把 content script 的 RPC（translate.batch / translate.text / translate.begin）
 *      转成协议消息，按 id 配对返回；
 *   3. 快捷键、右键菜单、进度角标这些小活儿。
 *
 * 翻译本身（缓存、术语表、文档上下文、可信度门禁）全在后端，扩展不重复实现。
 */

const DEFAULTS = {
  wsUrl: "ws://127.0.0.1:8765",
  target: "zh-CN",
  minChars: 8,
  maxBatchChars: 1200,
  auto: false,
  mode: "off", // off | bilingual | translated
  context: true, // 翻译前先让后端建一次文档上下文（术语表）
};

let socket = null;
let connecting = null;
let seq = 0;
/** @type {Map<string, {resolve: Function, reject: Function}>} */
const pending = new Map();

function getSettings() {
  return new Promise((resolve) => chrome.storage.sync.get(DEFAULTS, resolve));
}

function rejectAll(reason) {
  for (const [, p] of pending) p.reject(new Error(reason));
  pending.clear();
}

/** 建立（或复用）WebSocket；失败时给出能直接照做的提示。 */
async function connect() {
  if (socket && socket.readyState === WebSocket.OPEN) return socket;
  if (connecting) return connecting;

  const { wsUrl } = await getSettings();
  connecting = new Promise((resolve, reject) => {
    let ws;
    try {
      ws = new WebSocket(wsUrl);
    } catch (e) {
      connecting = null;
      reject(new Error(`地址无效：${wsUrl}`));
      return;
    }
    const timer = setTimeout(() => {
      try {
        ws.close();
      } catch {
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
      } catch {
        /* ignore */
      }
      reject(
        new Error(
          `连不上 ${wsUrl}。请先在本机启动翻译后端：python -m package.document.translate_system.cli serve`
        )
      );
    };
    ws.onclose = () => {
      if (socket === ws) socket = null;
      rejectAll("与翻译后端的连接已断开");
    };
    ws.onmessage = (event) => {
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      const id = msg && msg.payload && msg.payload.id;
      if (!id) return;
      const waiter = pending.get(id);
      if (!waiter) return;
      pending.delete(id);
      const action = String(msg.action || "");
      if (action.endsWith(".error")) {
        waiter.reject(new Error(msg.payload.error || msg.payload.message || "翻译失败"));
      } else {
        waiter.resolve(msg.payload);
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
  if (port.name !== "butler-translate") return;
  port.onMessage.addListener(async (msg) => {
    if (!msg || msg.type !== "rpc") return;
    try {
      const data = await rpc(msg.action, msg.payload || {});
      port.postMessage({ type: "rpc-result", id: msg.id, ok: true, data });
    } catch (error) {
      port.postMessage({
        type: "rpc-result",
        id: msg.id,
        ok: false,
        error: String((error && error.message) || error),
      });
    }
  });
});

// ── 进度角标 ──
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg) return;
  // 进度角标画在发消息的那个标签页上（content script 拿不到自己的 tabId）
  const tabId = (sender && sender.tab && sender.tab.id) || msg.tabId;
  if (!tabId) return;
  if (msg.type === "progress") {
    const { done = 0, total = 0 } = msg;
    const text = total ? `${Math.min(99, Math.round((done / total) * 100))}%` : "";
    chrome.action.setBadgeBackgroundColor({ color: "#3B6CF6" });
    chrome.action.setBadgeText({ tabId, text });
  }
  if (msg.type === "clear-progress") {
    chrome.action.setBadgeText({ tabId, text: "" });
  }
});

// ── 快捷键：Alt+T 开关 ──
chrome.commands.onCommand.addListener(async (command) => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id) return;
  const settings = await getSettings();

  if (command === "toggle-translate") {
    const next = settings.mode === "off" ? "bilingual" : "off";
    await chrome.storage.sync.set({ mode: next });
  } else if (command === "toggle-display") {
    // 双语 ↔ 仅译文；关着的时候顺手打开
    const next = settings.mode === "bilingual" ? "translated" : "bilingual";
    await chrome.storage.sync.set({ mode: next });
  } else if (command === "toggle-hover") {
    const next = settings.displayMode === "hover" ? "always" : "hover";
    await chrome.storage.sync.set({ displayMode: next });
  } else {
    return;
  }
  chrome.tabs.sendMessage(tab.id, { type: "butler-mode-changed" }).catch(() => {});
});

// ── 右键菜单：翻译选中文本 ──
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "butler-translate-selection",
    title: "用 Butler 翻译选中文本",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "butler-translate-selection" || !tab || !tab.id) return;
  try {
    const data = await rpc("translate.text", { text: info.selectionText || "", to: (await getSettings()).target });
    chrome.tabs.sendMessage(tab.id, {
      type: "butler-selection-result",
      source: info.selectionText || "",
      translated: data.translated || "",
    });
  } catch (error) {
    chrome.tabs.sendMessage(tab.id, {
      type: "butler-selection-result",
      source: info.selectionText || "",
      error: String((error && error.message) || error),
    });
  }
});
