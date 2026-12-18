"use strict";
/**
 * Butler Translate · 公共设置与协议类型
 *
 * 这是个**普通脚本**（不是 ES 模块）：content / popup / options 在页面里按顺序加载，
 * background 用 `importScripts("shared.js")` 引入，四个入口共用同一份默认值与类型，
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
    };
    ButlerShared.STYLE_NAMES = ["minimal", "border", "underline", "card"];
    function loadSettings() {
        return new Promise((resolve) => {
            chrome.storage.sync.get(ButlerShared.DEFAULT_SETTINGS, (value) => {
                resolve({ ...ButlerShared.DEFAULT_SETTINGS, ...value });
            });
        });
    }
    ButlerShared.loadSettings = loadSettings;
    function saveSettings(patch) {
        return chrome.storage.sync.set(patch);
    }
    ButlerShared.saveSettings = saveSettings;
})(ButlerShared || (ButlerShared = {}));
