"use strict";
/** Butler Translate · 设置页 */
(() => {
    function el(id) {
        const node = document.getElementById(id);
        if (!node)
            throw new Error(`缺少元素 #${id}`);
        return node;
    }
    void ButlerShared.loadSettings().then((settings) => {
        el("wsUrl").value = settings.wsUrl;
        el("target").value = settings.target;
        el("minChars").value = String(settings.minChars);
        el("maxBatchChars").value = String(settings.maxBatchChars);
        el("auto").checked = Boolean(settings.auto);
        el("context").checked = Boolean(settings.context);
        el("style").value = settings.style;
        el("fontScale").value = String(settings.fontScale);
        el("displayMode").value = settings.displayMode;
        el("scope").value = settings.scope;
    });
    el("save").addEventListener("click", async () => {
        // 只写设置页负责的字段；mode 归弹窗和快捷键管，别在这里覆盖
        const patch = {
            wsUrl: el("wsUrl").value.trim() || ButlerShared.DEFAULT_SETTINGS.wsUrl,
            target: el("target").value,
            minChars: Math.max(1, Number(el("minChars").value) || 8),
            maxBatchChars: Math.max(200, Number(el("maxBatchChars").value) || 1200),
            auto: el("auto").checked,
            context: el("context").checked,
            style: el("style").value,
            fontScale: Math.min(1.2, Math.max(0.8, Number(el("fontScale").value) || 1)),
            displayMode: el("displayMode").value,
            scope: el("scope").value,
        };
        await ButlerShared.saveSettings(patch);
        el("saved").textContent = "已保存";
        setTimeout(() => {
            el("saved").textContent = "";
        }, 1800);
    });
})();
