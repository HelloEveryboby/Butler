/** Butler Translate · 设置页 */

(() => {
  function el<T extends HTMLElement>(id: string): T {
    const node = document.getElementById(id);
    if (!node) throw new Error(`缺少元素 #${id}`);
    return node as T;
  }

  void ButlerShared.loadSettings().then((settings) => {
    el<HTMLInputElement>("wsUrl").value = settings.wsUrl;
    el<HTMLSelectElement>("target").value = settings.target;
    el<HTMLInputElement>("minChars").value = String(settings.minChars);
    el<HTMLInputElement>("maxBatchChars").value = String(settings.maxBatchChars);
    el<HTMLInputElement>("auto").checked = Boolean(settings.auto);
    el<HTMLInputElement>("context").checked = Boolean(settings.context);
    el<HTMLSelectElement>("style").value = settings.style;
    el<HTMLInputElement>("fontScale").value = String(settings.fontScale);
    el<HTMLSelectElement>("displayMode").value = settings.displayMode;
    el<HTMLSelectElement>("scope").value = settings.scope;
  });

  el("save").addEventListener("click", async () => {
    // 只写设置页负责的字段；mode 归弹窗和快捷键管，别在这里覆盖
    const patch: Partial<ButlerShared.Settings> = {
      wsUrl: el<HTMLInputElement>("wsUrl").value.trim() || ButlerShared.DEFAULT_SETTINGS.wsUrl,
      target: el<HTMLSelectElement>("target").value,
      minChars: Math.max(1, Number(el<HTMLInputElement>("minChars").value) || 8),
      maxBatchChars: Math.max(200, Number(el<HTMLInputElement>("maxBatchChars").value) || 1200),
      auto: el<HTMLInputElement>("auto").checked,
      context: el<HTMLInputElement>("context").checked,
      style: el<HTMLSelectElement>("style").value as ButlerShared.StyleName,
      fontScale: Math.min(1.2, Math.max(0.8, Number(el<HTMLInputElement>("fontScale").value) || 1)),
      displayMode: el<HTMLSelectElement>("displayMode").value as ButlerShared.DisplayMode,
      scope: el<HTMLSelectElement>("scope").value as ButlerShared.Scope,
    };
    await ButlerShared.saveSettings(patch);
    el("saved").textContent = "已保存";
    setTimeout(() => {
      el("saved").textContent = "";
    }, 1800);
  });
})();
