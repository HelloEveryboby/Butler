"use strict";
/**
 * Butler Translate · 设置页
 *
 * 除了常规开关，还负责三件「沉浸式」周边的管理：
 *   - 网站规则（URL 通配 → 自动 / 从不 / 双语 / 仅译文）；
 *   - 术语库增删、主翻译源与 AI 专家预设切换（都走后端 WS）；
 *   - 文档双语导出（PDF/EPUB/TXT/MD/HTML/SRT/VTT）→ 下载。
 */
(() => {
    function el(id) {
        const node = document.getElementById(id);
        if (!node)
            throw new Error(`缺少元素 #${id}`);
        return node;
    }
    function setStatus(id, text) {
        el(id).textContent = text;
    }
    const TEXT_KEYS = [
        "wsUrl",
        "target",
        "scope",
        "inputMode",
        "excludeSelectors",
        "subtitleMode",
        "subtitleOrder",
        "style",
        "displayMode",
        "position",
        "customCss",
    ];
    const NUMBER_KEYS = [
        "minChars",
        "maxBatchChars",
        "subtitleFontSize",
        "fontScale",
        "meetingFontSize",
    ];
    const BOOL_KEYS = [
        "auto",
        "context",
        "selectionAuto",
        "hoverKey",
        "floatingBall",
        "inputFloat",
        "pdfOcr",
        "imageEnabled",
        "imageHoverButton",
        "imageOverlay",
        "mangaAuto",
        "meetingEnabled",
        "meetingAuto",
        "meetingShowSource",
        "subtitleEnabled",
        "subtitleAuto",
        "subtitleLearning",
    ];
    let draftRules = [];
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
    function fillAdapters() {
        const video = ButlerShared.siteAdaptersByKind("video");
        const manga = ButlerShared.siteAdaptersByKind("manga");
        const meeting = ButlerShared.siteAdaptersByKind("meeting");
        el("adapters-summary").textContent =
            `已内置 ${ButlerShared.SITE_ADAPTERS.length} 个站点适配：` +
                `视频字幕 ${video.length} 个、漫画 ${manga.length} 个、会议同传 ${meeting.length} 个。`;
        el("adapters-list").textContent =
            `视频：${video.map((item) => item.name).join("、")}；` +
                `漫画：${manga.map((item) => item.name).join("、")}；` +
                `会议：${meeting.map((item) => item.name).join("、")}`;
    }
    function renderRules() {
        const host = el("rules");
        host.innerHTML = "";
        if (!draftRules.length) {
            const empty = document.createElement("p");
            empty.className = "hint";
            empty.textContent = "还没有网站规则。";
            host.appendChild(empty);
            return;
        }
        draftRules.forEach((rule, index) => {
            const row = document.createElement("div");
            row.className = "rule-row";
            const pattern = document.createElement("input");
            pattern.type = "text";
            pattern.value = rule.pattern;
            pattern.placeholder = "*://*.example.com/*";
            pattern.addEventListener("input", () => {
                draftRules[index].pattern = pattern.value;
            });
            const action = document.createElement("select");
            for (const name of Object.keys(ButlerShared.SITE_RULE_LABELS)) {
                const option = document.createElement("option");
                option.value = name;
                option.textContent = ButlerShared.SITE_RULE_LABELS[name];
                if (rule.action === name)
                    option.selected = true;
                action.appendChild(option);
            }
            action.addEventListener("change", () => {
                draftRules[index].action = action.value;
            });
            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "ghost";
            remove.textContent = "删除";
            remove.addEventListener("click", () => {
                draftRules.splice(index, 1);
                renderRules();
            });
            row.appendChild(pattern);
            row.appendChild(action);
            row.appendChild(remove);
            host.appendChild(row);
        });
    }
    function fillForm(settings) {
        for (const key of TEXT_KEYS) {
            const input = el(key);
            input.value = String(settings[key] ?? "");
        }
        for (const key of NUMBER_KEYS) {
            el(key).value = String(settings[key] ?? "");
        }
        for (const key of BOOL_KEYS) {
            el(key).checked = Boolean(settings[key]);
        }
        draftRules = (settings.siteRules || []).map((rule) => ({ ...rule }));
        renderRules();
    }
    function collectForm() {
        const patch = {};
        for (const key of TEXT_KEYS) {
            const input = el(key);
            patch[key] = input.value;
        }
        for (const key of NUMBER_KEYS) {
            const input = el(key);
            const fallback = ButlerShared.DEFAULT_SETTINGS[key];
            const value = Number(input.value);
            patch[key] = Number.isFinite(value) && value > 0 ? value : fallback;
        }
        for (const key of BOOL_KEYS) {
            patch[key] = el(key).checked;
        }
        patch.siteRules = draftRules
            .map((rule) => ({ pattern: String(rule.pattern || "").trim(), action: rule.action }))
            .filter((rule) => rule.pattern.length > 0);
        return patch;
    }
    let savedTimer = 0;
    async function save(silent = false) {
        const patch = collectForm();
        await ButlerShared.saveSettings(patch);
        if (!silent) {
            el("saved").textContent = "已保存 ✓";
            clearTimeout(savedTimer);
            savedTimer = window.setTimeout(() => {
                el("saved").textContent = "";
            }, 2000);
        }
    }
    // ── 翻译源 / 专家预设 ──
    async function loadProviders() {
        const select = el("provider");
        try {
            const data = await ButlerShared.rpcCall("providers.list", {});
            select.innerHTML = "";
            for (const provider of data.providers || []) {
                const option = document.createElement("option");
                option.value = provider.id;
                option.textContent = `${provider.name}${provider.model ? ` · ${provider.model}` : ""}`;
                if (provider.active || provider.id === data.active)
                    option.selected = true;
                select.appendChild(option);
            }
            setStatus("backend-status", `已连接后端，当前翻译源：${data.active || "—"}`);
        }
        catch (error) {
            select.innerHTML = '<option value="">未连接后端</option>';
            setStatus("backend-status", `未连接后端：${String(error.message || error)}（翻译设置仍可保存）`);
        }
    }
    async function loadPresets() {
        const select = el("preset");
        try {
            const data = await ButlerShared.rpcCall("preset.list", {});
            select.innerHTML = "";
            for (const preset of data.presets || []) {
                const option = document.createElement("option");
                option.value = preset.id;
                option.textContent = preset.name;
                if (preset.id === data.active)
                    option.selected = true;
                select.appendChild(option);
            }
        }
        catch {
            select.innerHTML = '<option value="">未连接后端</option>';
        }
    }
    // ── 术语库 ──
    async function loadGlossary() {
        const host = el("term-list");
        try {
            const data = await ButlerShared.rpcCall("glossary.list", {});
            const entries = Object.entries(data.terms || {});
            host.innerHTML = "";
            if (!entries.length) {
                const empty = document.createElement("span");
                empty.className = "status";
                empty.textContent = "术语库为空：添加后，所有网页与文档翻译都会强制使用这里指定的译名。";
                host.appendChild(empty);
                return;
            }
            for (const [source, target] of entries) {
                const item = document.createElement("div");
                item.className = "term-item";
                const left = document.createElement("span");
                left.textContent = source;
                const right = document.createElement("span");
                right.textContent = `→ ${target}`;
                const remove = document.createElement("button");
                remove.type = "button";
                remove.className = "ghost";
                remove.textContent = "删除";
                remove.addEventListener("click", async () => {
                    try {
                        await ButlerShared.rpcCall("glossary.remove", { source });
                        await loadGlossary();
                    }
                    catch (error) {
                        setStatus("term-status", `删除失败：${String(error.message || error)}`);
                    }
                });
                item.appendChild(left);
                item.appendChild(right);
                item.appendChild(remove);
                host.appendChild(item);
            }
            setStatus("term-status", `共 ${entries.length} 条术语`);
        }
        catch (error) {
            host.innerHTML = "";
            const fail = document.createElement("span");
            fail.className = "status";
            fail.textContent = `术语库加载失败：${String(error.message || error)}`;
            host.appendChild(fail);
        }
    }
    // ── 文档双语导出 ──
    function dataUrlToBlob(dataUrl) {
        const comma = dataUrl.indexOf(",");
        const meta = dataUrl.slice(5, comma);
        const mime = /^([^;]+)/.exec(meta)?.[1] || "application/octet-stream";
        const binary = atob(dataUrl.slice(comma + 1));
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i += 1)
            bytes[i] = binary.charCodeAt(i);
        return new Blob([bytes], { type: mime });
    }
    let downloadUrl = "";
    async function translateDocument() {
        const input = el("doc-file");
        const file = input.files && input.files[0];
        const button = el("doc-translate");
        if (!file) {
            setStatus("doc-status", "请先选择一个文档文件。");
            return;
        }
        button.disabled = true;
        setStatus("doc-status", `正在翻译 ${file.name} …（保持后端运行）`);
        try {
            const settings = await ButlerShared.loadSettings();
            const base64 = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => {
                    const result = String(reader.result || "");
                    resolve(result.slice(result.indexOf(",") + 1));
                };
                reader.onerror = () => reject(new Error("读取文件失败"));
                reader.readAsDataURL(file);
            });
            const data = await ButlerShared.rpcCall("export.document", {
                fileBase64: base64,
                filename: file.name,
                to: settings.target,
                from: "auto",
            });
            const blob = dataUrlToBlob(data.dataUrl);
            if (downloadUrl)
                URL.revokeObjectURL(downloadUrl);
            downloadUrl = URL.createObjectURL(blob);
            const link = el("doc-download");
            link.href = downloadUrl;
            link.download = data.filename;
            link.style.display = "inline";
            link.textContent = `下载 ${data.filename}（${Math.max(1, Math.round(data.size / 1024))} KB）`;
            link.click();
            setStatus("doc-status", `完成：${data.filename} 已生成并开始下载。`);
        }
        catch (error) {
            setStatus("doc-status", `导出失败：${String(error.message || error)}`);
        }
        finally {
            button.disabled = false;
        }
    }
    document.addEventListener("DOMContentLoaded", async () => {
        fillStyleOptions();
        fillAdapters();
        const settings = await ButlerShared.loadSettings();
        fillForm(settings);
        el("add-rule").addEventListener("click", () => {
            draftRules.push({ pattern: "*://*.example.com/*", action: "auto" });
            renderRules();
        });
        el("provider").addEventListener("change", async (event) => {
            const id = event.target.value;
            if (!id)
                return;
            try {
                await ButlerShared.rpcCall("providers.select", { id });
                setStatus("backend-status", `已切换翻译源：${id}`);
            }
            catch (error) {
                setStatus("backend-status", `切换失败：${String(error.message || error)}`);
            }
        });
        el("preset").addEventListener("change", async (event) => {
            const id = event.target.value;
            if (!id)
                return;
            try {
                await ButlerShared.rpcCall("preset.select", { id });
            }
            catch (error) {
                setStatus("backend-status", `预设切换失败：${String(error.message || error)}`);
            }
        });
        el("term-add").addEventListener("click", async () => {
            const source = el("term-source").value.trim();
            const target = el("term-target").value.trim();
            if (!source || !target) {
                setStatus("term-status", "原文术语与译名都要填写。");
                return;
            }
            try {
                await ButlerShared.rpcCall("glossary.add", { source, target });
                el("term-source").value = "";
                el("term-target").value = "";
                await loadGlossary();
            }
            catch (error) {
                setStatus("term-status", `添加失败：${String(error.message || error)}`);
            }
        });
        el("doc-translate").addEventListener("click", () => void translateDocument());
        el("save").addEventListener("click", () => void save());
        el("reset").addEventListener("click", async () => {
            await ButlerShared.saveSettings({ ...ButlerShared.DEFAULT_SETTINGS, siteRules: [] });
            fillForm({ ...ButlerShared.DEFAULT_SETTINGS, siteRules: [] });
            el("saved").textContent = "已恢复默认 ✓";
        });
        // 任意控件改动自动保存（避免用户忘了点保存）
        document.addEventListener("change", (event) => {
            const target = event.target;
            if (!(target instanceof HTMLElement))
                return;
            if (!target.closest("fieldset"))
                return;
            if (target.closest("#term-source, #term-target, #doc-file"))
                return;
            if (target.id === "provider" || target.id === "preset")
                return;
            if (target.id === "add-rule")
                return;
            if (target.tagName === "INPUT" || target.tagName === "SELECT" || target.tagName === "TEXTAREA") {
                void save(true);
            }
        });
        void loadProviders();
        void loadPresets();
        void loadGlossary();
    });
})();
