/** Butler Translate · 设置页 */

const DEFAULTS = {
  wsUrl: "ws://127.0.0.1:8765",
  target: "zh-CN",
  minChars: 8,
  maxBatchChars: 1200,
  auto: false,
  context: true,
  mode: "off",
};

const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (settings) => {
  $("wsUrl").value = settings.wsUrl;
  $("target").value = settings.target;
  $("minChars").value = settings.minChars;
  $("maxBatchChars").value = settings.maxBatchChars;
  $("auto").checked = Boolean(settings.auto);
  $("context").checked = Boolean(settings.context);
});

$("save").addEventListener("click", async () => {
  const next = {
    wsUrl: $("wsUrl").value.trim() || DEFAULTS.wsUrl,
    target: $("target").value,
    minChars: Math.max(1, Number($("minChars").value) || DEFAULTS.minChars),
    maxBatchChars: Math.max(200, Number($("maxBatchChars").value) || DEFAULTS.maxBatchChars),
    auto: $("auto").checked,
    context: $("context").checked,
  };
  await chrome.storage.sync.set(next);
  $("saved").textContent = "已保存";
  setTimeout(() => {
    $("saved").textContent = "";
  }, 1800);
});
