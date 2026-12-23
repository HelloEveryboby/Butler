/* ══════════════════════════════════════════════════════════════
   app.js —— 壳层行为：图标注入 / 导航高亮 / 抽屉 / Toast / 开关
   页面只写业务交互，壳层三件事都在这里，保证每页一致。
   ══════════════════════════════════════════════════════════════ */

(function () {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.prototype.slice.call(root.querySelectorAll(sel));

  /* 1. Lucide 图标内联注入（零外链） */
  function hydrate(root) {
    $$("[data-icon]", root || document).forEach(function (el) {
      if (el.dataset.iconDone) return;
      const name = el.dataset.icon;
      const body = window.ICONS && window.ICONS[name];
      if (!body) return;
      el.innerHTML =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        body +
        "</svg>";
      el.dataset.iconDone = "1";
    });
  }

  /* 2. 底部导航高亮：唯一机制 —— body[data-page] 与 [data-nav] 对齐 */
  function markNav() {
    const page = document.body.dataset.page;
    $$(".tabbar [data-nav]").forEach(function (link) {
      const on = link.dataset.nav === page;
      link.classList.toggle("is-active", on);
      if (on) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }

  /* 3. 初始化流程的步骤条：仅 setup 页面有 data-step */
  function markStep() {
    const n = Number(document.body.dataset.step || 0);
    if (!n) return;
    const label = $("[data-step-label]");
    if (label) label.textContent = n + " / 5";
    $$("[data-steps] i").forEach(function (dot, i) {
      dot.classList.toggle("is-done", i + 1 < n);
      dot.classList.toggle("is-now", i + 1 === n);
    });
  }

  /* 4. 底部抽屉 */
  function openSheet(name) {
    const layer = $("#layer");
    if (!layer) return;
    let html = "";
    if (name === "notices") {
      html = noticeSheet();
    } else {
      const tpl = document.querySelector('template[data-sheet-content="' + name + '"]');
      if (tpl) html = tpl.innerHTML;
    }
    if (!html) return;
    openSheetHTML(html);
  }

  function openSheetHTML(html) {
    const layer = $("#layer");
    if (!layer || !html) return;
    layer.innerHTML = '<div class="scrim" data-close></div>' + html;
    hydrate(layer);
    requestAnimationFrame(function () {
      layer.classList.add("is-open");
    });
  }

  function closeSheet() {
    const layer = $("#layer");
    if (!layer || !layer.classList.contains("is-open")) return;
    layer.classList.remove("is-open");
    window.setTimeout(function () {
      if (!layer.classList.contains("is-open")) layer.innerHTML = "";
    }, 300);
  }

  function noticeSheet() {
    const rows = window.DB.notices
      .map(function (n) {
        return (
          '<div class="row"><span class="row-ico"><i data-icon="bell"></i></span>' +
          '<span class="row-main"><span class="row-title">' +
          n.title +
          '</span><span class="row-sub">' +
          n.desc +
          '</span></span>' +
          '<span class="row-end"><span class="mono">' +
          n.time +
          "</span></span></div>"
        );
      })
      .join("");
    return (
      '<div class="sheet"><div class="sheet-grip"></div>' +
      "<h2>消息</h2><p class=\"sheet-sub\">管家最近的动静 · 点击关闭</p>" +
      '<div class="list">' +
      rows +
      "</div>" +
      '<div class="sheet-actions"><button class="btn btn-primary btn-block" type="button" data-close>知道了</button></div>' +
      "</div>"
    );
  }

  /* 4. Toast */
  let toastTimer = 0;
  function toast(message) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      el.classList.remove("show");
    }, 2400);
  }

  /* 5. 开关：持久化到 localStorage（api.saveSettings 里已有 TODO 换真实接口） */
  function applySettings() {
    const saved = window.readSettings ? window.readSettings() : {};
    $$(".switch[data-setting]").forEach(function (sw) {
      const key = sw.dataset.setting;
      if (!(key in saved)) return;
      sw.classList.toggle("is-on", !!saved[key]);
      sw.setAttribute("aria-pressed", String(!!saved[key]));
    });
  }

  document.addEventListener("click", function (event) {
    const back = event.target.closest("[data-back]");
    if (back) {
      event.preventDefault();
      window.location.href = back.dataset.back;
      return;
    }
    const trigger = event.target.closest("[data-sheet]");
    if (trigger) {
      event.preventDefault();
      openSheet(trigger.dataset.sheet);
      return;
    }
    if (event.target.closest("[data-close]")) {
      closeSheet();
      return;
    }
    const sw = event.target.closest(".switch");
    if (sw) {
      const on = !sw.classList.contains("is-on");
      sw.classList.toggle("is-on", on);
      sw.setAttribute("aria-pressed", String(on));
      const key = sw.dataset.setting;
      if (key && window.API) window.API.saveSettings({ [key]: on });
      return;
    }
    const demo = event.target.closest("[data-demo]");
    if (demo) {
      event.preventDefault();
      toast(demo.dataset.demo + "将在 v2 接入");
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeSheet();
  });

  hydrate(document);
  markNav();
  markStep();
  applySettings();

  window.App = {
    $: $,
    $$: $$,
    hydrate: hydrate,
    toast: toast,
    openSheet: openSheet,
    openSheetHTML: openSheetHTML,
    closeSheet: closeSheet,
  };
})();
