"use strict";
/**
 * Butler Translate · 弹窗
 *
 * 看本页翻了多少、切模式/样式/位置，管理本站规则，开 PDF 阅读器与文档导出。
 * 后端健康检查是「探一下就走」，连不上不阻塞任何操作。
 */
(() => {
    function el(id) {
        const node = document.getElementById(id);
        if (!node)
            throw new Error(`缺少元素 #${id}`);
        return node;
    }
    function activeTab() {
        return new Promise((resolve) => {
            chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => resolve(tabs[0]));
        });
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
            el(`mode-${name}`).setAttribute("aria-pressed", String(mode === name));
        }
    }
    /** 探一次后端，只为了给个红绿点；失败不阻塞任何操作。 */
    function probeBackend(wsUrl) {
        return new Promise((resolve) => {
            let settled = false;
            const done = (ok, reason) => {
                if (settled)
                    return;
                settled = true;
                resolve({ ok, reason });
            };
            let ws;
            try {
                ws = new WebSocket(wsUrl);
            }
            catch {
                done(false, "地址无效");
                return;
            }
            const timer = setTimeout(() => {
                try {
                    ws.close();
                }
                catch {
                    /* ignore */
                }
                done(false, "连接超时");
            }, 1200);
            ws.onopen = () => {
                clearTimeout(timer);
                try {
                    ws.close();
                }
                catch {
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
    function fillStyleOptions() {
        const select = el("style");
        select.innerHTML = "";
        for (const name of ButlerShared.STYLE_NAMES) {
            const option = document.createElement("option");
            option.value = name;
            option.textContent = ButlerShared.STYLE_LABELS[name] || name;
            select.appendChild(option);
        }
    }
    const TOGGLE_KEYS = [
        "auto",
        "context",
        "selectionAuto",
        "hoverKey",
        "floatingBall",
        "subtitleEnabled",
        "imageEnabled",
        "imageHoverButton",
        "imageOverlay",
        "inputFloat",
        "meetingEnabled",
    ];
    async function refreshProvider() {
        try {
            const data = await ButlerShared.rpcCall("providers.list", {});
            const active = (data.providers || []).find((p) => p.active || p.id === data.active);
            el("provider").textContent = `翻译源：${active ? active.name : data.active || "—"}`;
        }
        catch {
            el("provider").textContent = "翻译源：未连接";
        }
    }
    async function refresh() {
        const settings = await ButlerShared.loadSettings();
        el("target").value = settings.target;
        el("style").value = settings.style;
        el("position").value = settings.position;
        el("displayMode").value = settings.displayMode;
        el("scope").value = settings.scope;
        el("inputMode").value = settings.inputMode;
        for (const key of TOGGLE_KEYS) {
            el(key).checked = Boolean(settings[key]);
        }
        const tab = await activeTab();
        const status = tab && tab.id
            ? await sendToTab(tab.id, { type: "butler-status" })
            : null;
        const stats = status?.stats || { seen: 0, done: 0, failed: 0 };
        setModeButtons(status?.mode || settings.mode);
        if (!status) {
            el("stats").textContent = "当前页面不支持注入（chrome:// 或扩展商店页），换个普通网页试试。";
        }
        else if (!stats.seen) {
            el("stats").textContent =
                status.mode === "off"
                    ? "本页还没开始翻译。点「翻译本页」或 Alt+T。"
                    : "本页还没有可翻译的段落。";
        }
        else {
            el("stats").textContent = `已发现 ${stats.seen} 段 · 已译 ${stats.done} 段${stats.failed ? ` · 失败 ${stats.failed}` : ""}`;
        }
        const url = tab?.url || "";
        const rule = ButlerShared.matchSiteRule(settings.siteRules, url || "about:blank");
        el("rule-state").textContent = rule
            ? `本站规则：${ButlerShared.SITE_RULE_LABELS[rule.action]}（${rule.pattern}）`
            : "本站规则：无（跟随全局设置）";
        const adapter = ButlerShared.matchSiteAdapter(url || "about:blank");
        const kindLabels = {
            video: "视频字幕",
            manga: "漫画气泡重绘",
            meeting: "会议同传",
        };
        el("adapter-state").textContent = adapter
            ? `站点适配：${adapter.name} · ${kindLabels[adapter.kind]}${adapter.note ? `（${adapter.note}）` : ""}`
            : "站点适配：通用正文 / 字幕 / 图片识别";
        const probe = await probeBackend(settings.wsUrl);
        el("dot").classList.toggle("ok", probe.ok);
        el("hint").textContent = probe.ok
            ? `已连上 ${settings.wsUrl}`
            : `${probe.reason}：请运行 python -m package.document.translate_system.cli serve`;
        void refreshProvider();
    }
    async function changeMode(mode) {
        await ButlerShared.saveSettings({ mode });
        setModeButtons(mode);
        const tab = await activeTab();
        if (!tab || !tab.id)
            return;
        if (mode === "off")
            await sendToTab(tab.id, { type: "butler-stop" });
        else
            await sendToTab(tab.id, { type: "butler-start" });
        setTimeout(() => void refresh(), 300);
    }
    async function applyRule(action) {
        const tab = await activeTab();
        const url = tab?.url || "";
        if (!/^https?:/.test(url)) {
            el("rule-state").textContent = "当前页面不是网页，无法设置网站规则。";
            return;
        }
        const pattern = ButlerShared.sitePatternFor(url);
        if (!pattern)
            return;
        const settings = await ButlerShared.loadSettings();
        const remaining = settings.siteRules.filter((rule) => !ButlerShared.ruleMatches(rule.pattern, url));
        if (action !== "clear")
            remaining.unshift({ pattern, action });
        await ButlerShared.saveSettings({ siteRules: remaining });
        setTimeout(() => void refresh(), 250);
    }
    document.addEventListener("DOMContentLoaded", () => {
        fillStyleOptions();
        void refresh();
        for (const name of ["off", "bilingual", "translated"]) {
            el(`mode-${name}`).addEventListener("click", () => void changeMode(name));
        }
        const selectBindings = [
            ["target", "target"],
            ["style", "style"],
            ["position", "position"],
            ["displayMode", "displayMode"],
            ["scope", "scope"],
            ["inputMode", "inputMode"],
        ];
        for (const [id, key] of selectBindings) {
            el(id).addEventListener("change", async (event) => {
                const value = event.target.value;
                await ButlerShared.saveSettings({ [key]: value });
                void refresh();
            });
        }
        for (const key of TOGGLE_KEYS) {
            el(key).addEventListener("change", async (event) => {
                const checked = event.target.checked;
                await ButlerShared.saveSettings({ [key]: checked });
                void refresh();
            });
        }
        el("rule-auto").addEventListener("click", () => void applyRule("auto"));
        el("rule-never").addEventListener("click", () => void applyRule("never"));
        el("rule-clear").addEventListener("click", () => void applyRule("clear"));
        el("open-pdf").addEventListener("click", async () => {
            const tab = await activeTab();
            const url = tab?.url && /^(https?:|file:)/.test(tab.url) ? tab.url : "";
            const target = chrome.runtime.getURL("pdf.html") + (url ? `?file=${encodeURIComponent(url)}` : "");
            void chrome.tabs.create({ url: target });
        });
        el("open-docs").addEventListener("click", () => {
            void chrome.tabs.create({ url: chrome.runtime.getURL("options.html#docs") });
        });
        el("start").addEventListener("click", async () => {
            const settings = await ButlerShared.loadSettings();
            if (settings.mode === "off")
                await ButlerShared.saveSettings({ mode: "bilingual" });
            setModeButtons("bilingual");
            const tab = await activeTab();
            if (tab && tab.id)
                await sendToTab(tab.id, { type: "butler-start" });
            setTimeout(() => void refresh(), 500);
        });
        el("stop").addEventListener("click", async () => {
            const tab = await activeTab();
            if (tab && tab.id)
                await sendToTab(tab.id, { type: "butler-stop" });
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
