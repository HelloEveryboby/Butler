/**
 * Butler Translate · 弹窗
 *
 * 只做三件事：看本页翻了多少、切模式、改几个最常用的选项。
 * 后端健康检查是「探一下就走」，连不上不阻塞任何操作。
 */
(() => {
  function el<T extends HTMLElement>(id: string): T {
    const node = document.getElementById(id);
    if (!node) throw new Error(`缺少元素 #${id}`);
    return node as T;
  }

  function activeTab(): Promise<chrome.tabs.Tab | undefined> {
    return new Promise((resolve) => {
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => resolve(tabs[0]));
    });
  }

  function sendToTab<T>(tabId: number, message: unknown): Promise<T | null> {
    return new Promise((resolve) => {
      chrome.tabs.sendMessage(tabId, message, (response: T) => {
        resolve(chrome.runtime.lastError ? null : response);
      });
    });
  }

  function setModeButtons(mode: ButlerShared.Mode): void {
    for (const name of ["off", "bilingual", "translated"] as const) {
      el(`mode-${name}`).setAttribute("aria-pressed", String(mode === name));
    }
  }

  /** 探一次后端，只为了给个红绿点；失败不阻塞任何操作。 */
  function probeBackend(wsUrl: string): Promise<{ ok: boolean; reason?: string }> {
    return new Promise((resolve) => {
      let settled = false;
      const done = (ok: boolean, reason?: string) => {
        if (settled) return;
        settled = true;
        resolve({ ok, reason });
      };
      let ws: WebSocket;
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

  async function refresh(): Promise<void> {
    const settings = await ButlerShared.loadSettings();
    el<HTMLSelectElement>("target").value = settings.target;
    el<HTMLSelectElement>("style").value = settings.style;
    el<HTMLSelectElement>("displayMode").value = settings.displayMode;
    el<HTMLSelectElement>("scope").value = settings.scope;
    setModeButtons(settings.mode);

    const tab = await activeTab();
    const status =
      tab && tab.id ? await sendToTab<ButlerShared.StatusResponse>(tab.id, { type: "butler-status" }) : null;
    const stats = status?.stats || { seen: 0, done: 0, failed: 0 };

    if (!status) {
      el("stats").textContent = "当前页面不支持注入（chrome:// 或扩展商店页），换个普通网页试试。";
    } else if (!stats.seen) {
      el("stats").textContent = "本页还没开始翻译。点「翻译本页」或 Alt+T。";
    } else {
      el("stats").textContent = `已发现 ${stats.seen} 段 · 已译 ${stats.done} 段${
        stats.failed ? ` · 失败 ${stats.failed}` : ""
      }`;
    }

    const probe = await probeBackend(settings.wsUrl);
    el("dot").classList.toggle("ok", probe.ok);
    el("hint").textContent = probe.ok
      ? `已连上 ${settings.wsUrl}`
      : `${probe.reason}：请运行 python -m package.document.translate_system.cli serve`;
  }

  async function changeMode(mode: ButlerShared.Mode): Promise<void> {
    await ButlerShared.saveSettings({ mode });
    setModeButtons(mode);
    const tab = await activeTab();
    if (!tab || !tab.id) return;
    if (mode === "off") await sendToTab(tab.id, { type: "butler-stop" });
    else await sendToTab(tab.id, { type: "butler-start" });
    setTimeout(() => void refresh(), 300);
  }

  document.addEventListener("DOMContentLoaded", () => {
    void refresh();

    for (const name of ["off", "bilingual", "translated"] as const) {
      el(`mode-${name}`).addEventListener("click", () => void changeMode(name));
    }

    el<HTMLSelectElement>("target").addEventListener("change", async (event) => {
      const value = (event.target as HTMLSelectElement).value;
      await ButlerShared.saveSettings({ target: value });
      void refresh();
    });

    const selectBindings: Array<[string, keyof ButlerShared.Settings]> = [
      ["style", "style"],
      ["displayMode", "displayMode"],
      ["scope", "scope"],
    ];
    for (const [id, key] of selectBindings) {
      el<HTMLSelectElement>(id).addEventListener("change", async (event) => {
        const value = (event.target as HTMLSelectElement).value;
        await ButlerShared.saveSettings({ [key]: value } as Partial<ButlerShared.Settings>);
        void refresh();
      });
    }

    el("start").addEventListener("click", async () => {
      const settings = await ButlerShared.loadSettings();
      if (settings.mode === "off") await ButlerShared.saveSettings({ mode: "bilingual" });
      setModeButtons("bilingual");
      const tab = await activeTab();
      if (tab && tab.id) await sendToTab(tab.id, { type: "butler-start" });
      setTimeout(() => void refresh(), 500);
    });

    el("stop").addEventListener("click", async () => {
      const tab = await activeTab();
      if (tab && tab.id) await sendToTab(tab.id, { type: "butler-stop" });
      await ButlerShared.saveSettings({ mode: "off" });
      setModeButtons("off");
      void refresh();
    });

    el("options").addEventListener("click", (event) => {
      event.preventDefault();
      chrome.runtime.openOptionsPage();
    });
  });
})();
