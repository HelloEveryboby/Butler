/** Butler Translate · 弹窗 */

const DEFAULTS = {
  wsUrl: "ws://127.0.0.1:8765",
  target: "zh-CN",
  mode: "off",
  auto: false,
  minChars: 8,
  maxBatchChars: 1200,
  context: true,
  style: "minimal",
  displayMode: "always",
  scope: "smart",
};

const $ = (id) => document.getElementById(id);

function getSettings() {
  return new Promise((resolve) => chrome.storage.sync.get(DEFAULTS, resolve));
}

function activeTab() {
  return new Promise((resolve) =>
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => resolve(tabs[0]))
  );
}

function sendToTab(tabId, message) {
  return new Promise((resolve) => {
    chrome.tabs.sendMessage(tabId, message, (response) => {
      resolve(chrome.runtime.lastError ? null : response);
    });
  });
}

function setModeButtons(mode) {
  for (const name of ["off", "bilingual", "translated"]) {
    $(`mode-${name}`).setAttribute("aria-pressed", String(mode === name));
  }
}

/** 探一次后端，只为了给个红绿点；失败不阻塞任何操作。 */
function probeBackend(wsUrl) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (ok, reason) => {
      if (settled) return;
      settled = true;
      resolve({ ok, reason });
    };
    let ws;
    try {
      ws = new WebSocket(wsUrl);
    } catch {
      done(false, "地址无效");
      return;
    }
    const timer = setTimeout(() => {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
      done(false, "连接超时");
    }, 1200);
    ws.onopen = () => {
      clearTimeout(timer);
      try {
        ws.close();
      } catch {
        /* ignore */
      }
      done(true);
    };
    ws.onerror = () => {
      clearTimeout(timer);
      done(false, "后端未启动");
    };
  });
}

async function refresh() {
  const settings = await getSettings();
  $("target").value = settings.target;
  $("style").value = settings.style;
  $("displayMode").value = settings.displayMode;
  $("scope").value = settings.scope;
  setModeButtons(settings.mode);

  const tab = await activeTab();
  const status = tab && tab.id ? await sendToTab(tab.id, { type: "butler-status" }) : null;
  const stats = (status && status.stats) || { seen: 0, done: 0, failed: 0 };

  if (!status) {
    $("stats").textContent = "当前页面不支持注入（chrome:// 或扩展商店页），换个普通网页试试。";
  } else if (!stats.seen) {
    $("stats").textContent = "本页还没开始翻译。点「翻译本页」或 Alt+T。";
  } else {
    $("stats").textContent = `已发现 ${stats.seen} 段 · 已译 ${stats.done} 段${
      stats.failed ? ` · 失败 ${stats.failed}` : ""
    }`;
  }

  const probe = await probeBackend(settings.wsUrl);
  $("dot").classList.toggle("ok", probe.ok);
  $("hint").textContent = probe.ok
    ? `已连上 ${settings.wsUrl}`
    : `${probe.reason}：请运行 python -m package.document.translate_system.cli serve`;
}

async function changeMode(mode) {
  await chrome.storage.sync.set({ mode });
  setModeButtons(mode);
  const tab = await activeTab();
  if (!tab || !tab.id) return;
  if (mode === "off") await sendToTab(tab.id, { type: "butler-stop" });
  else await sendToTab(tab.id, { type: "butler-start" });
  setTimeout(refresh, 300);
}

document.addEventListener("DOMContentLoaded", () => {
  refresh();

  for (const name of ["off", "bilingual", "translated"]) {
    $(`mode-${name}`).addEventListener("click", () => changeMode(name));
  }

  $("target").addEventListener("change", async (event) => {
    await chrome.storage.sync.set({ target: event.target.value });
    refresh();
  });

  for (const [id, key] of [
    ["style", "style"],
    ["displayMode", "displayMode"],
    ["scope", "scope"],
  ]) {
    $(id).addEventListener("change", async (event) => {
      await chrome.storage.sync.set({ [key]: event.target.value });
      refresh();
    });
  }

  $("start").addEventListener("click", async () => {
    const settings = await getSettings();
    if (settings.mode === "off") await chrome.storage.sync.set({ mode: "bilingual" });
    setModeButtons("bilingual");
    const tab = await activeTab();
    if (tab && tab.id) await sendToTab(tab.id, { type: "butler-start" });
    setTimeout(refresh, 500);
  });

  $("stop").addEventListener("click", async () => {
    const tab = await activeTab();
    if (tab && tab.id) await sendToTab(tab.id, { type: "butler-stop" });
    await chrome.storage.sync.set({ mode: "off" });
    setModeButtons("off");
    refresh();
  });

  $("options").addEventListener("click", (event) => {
    event.preventDefault();
    chrome.runtime.openOptionsPage();
  });
});
