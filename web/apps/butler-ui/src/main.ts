/**
 * Butler 面板主入口 —— 终端工作台 v3（参照 Claude Code / Codex 的主界面）。
 *
 * 主界面：左侧一条窄导航（7 个分区各一页），主区域一次只显示一页；
 * 默认落在「对话」——上面是消息/步骤流，底部是输入框。
 * 路由用 hash：`#/chat`、`#/today`、`#/activity` …，浏览器前进/后退可用，未知分区走 404。
 *
 * 壳层（`shell.ts`）：顶栏右侧搜索 / 通知 / 头像菜单、右侧抽屉（个人中心、通知中心、
 * 帮助、反馈、关于、更新日志、隐私与协议）、确认框、首次引导、更新提示、
 * 启动骨架屏、连接页（登录）、网络异常页、404 页。
 */

import {
  adoptTokenFromHash,
  ApiError,
  call,
  clearToken,
  getBase,
  getToken,
  setBase,
  setToken,
  type Bootstrap,
} from "./api";
import { clear, closeModal, h, openModal } from "./ui";
import { renderZone, ZONE_ICONS, zoneChips, zoneTitle, ZONE_SUBS } from "./screens/unified";
import { autoFocusInput } from "./screens/chat";
import { openLlmSettings } from "./screens/settings";
import {
  afterBoot,
  build404Page,
  buildConnectPage,
  buildSkeleton,
  closeDrawer,
  confirmDialog,
  initShell,
  type ShellHost,
} from "./shell";

const view = document.getElementById("view") as HTMLElement;
const titleNode = document.getElementById("screen-title") as HTMLElement;
const subNode = document.getElementById("screen-sub") as HTMLElement;
const rail = document.getElementById("rail") as HTMLElement;
const appNode = document.getElementById("app") as HTMLElement;
const brandBtn = document.querySelector<HTMLElement>(".side-brand");

let bootstrap: Bootstrap | null = null;
let cleanup: (() => void) | null = null;
let mountSeq = 0;
let current: string | null = null;

const zones = zoneChips();
const DEFAULT_ZONE = "chat";

function isZone(id: string): boolean {
  return zones.some((zone) => zone.id === id);
}

/** 从 location.hash 解析分区：`#/chat`、`#chat`、`#/activity` 都认；返回去掉首尾斜杠后的第一段 */
function parseHash(): string {
  return window.location.hash.replace(/^#\/?/, "").split(/[/?]/)[0] ?? "";
}

// ── 侧栏导航 ────────────────────────────────────────────────────────

function waitingCount(): number {
  const waiting = Number((bootstrap as { waiting?: number } | null)?.waiting ?? 0);
  return Number.isFinite(waiting) && waiting > 0 ? waiting : 0;
}

function paintNav(active?: string | null): void {
  clear(rail);
  for (const zone of zones) {
    const badge = zone.id === "today" && waitingCount() > 0
      ? h("span", { class: "nav-badge", text: String(waitingCount()) })
      : null;
    rail.append(
      h(
        "button",
        {
          class: `nav-item${active === zone.id ? " active" : ""}`,
          type: "button",
          dataset: { zone: zone.id },
          "aria-current": active === zone.id ? "page" : undefined,
          onclick: () => go(zone.id),
        },
        h("span", { class: "nav-icon", "aria-hidden": "true", html: ZONE_ICONS[zone.id] ?? "" }),
        h("span", { class: "nav-label", text: zone.title }),
        badge,
      ),
    );
  }
}

function setSub(text: string): void {
  subNode.textContent = text;
}

// ── 路由 ────────────────────────────────────────────────────────────

/** 切到某个分区页：改 hash 触发 hashchange；若已经在同一页，就重新挂载一次（相当于刷新本页） */
function go(id: string): void {
  if (!isZone(id)) {
    window.location.hash = `#/${id}`;
    return;
  }
  if (parseHash() === id && current === id) {
    void route();
    return;
  }
  window.location.hash = `#/${id}`;
}

function renderSkeleton(): void {
  appNode.classList.remove("disconnected");
  paintNav(null);
  titleNode.textContent = "Butler";
  setSub("正在载入…");
  view.replaceChildren(buildSkeleton());
}

/** 404 未知分区 */
function render404(): void {
  if (cleanup) cleanup();
  cleanup = null;
  current = null;
  appNode.classList.remove("disconnected");
  titleNode.textContent = "404";
  setSub("找不到这个页面");
  paintNav(null);
  clear(rail);
  for (const zone of zones) {
    rail.append(
      h("button", {
        class: "nav-item",
        type: "button",
        dataset: { zone: zone.id },
        onclick: () => go(zone.id),
      },
      h("span", { class: "nav-icon", "aria-hidden": "true", html: ZONE_ICONS[zone.id] ?? "" }),
      h("span", { class: "nav-label", text: zone.title }),
      ),
    );
  }
  view.replaceChildren(
    build404Page((zone) => {
      go(zone);
    }),
  );
}

async function mount(id: string): Promise<void> {
  const seq = ++mountSeq;
  if (cleanup) cleanup();
  cleanup = null;
  appNode.classList.remove("disconnected");
  current = id;
  titleNode.textContent = zoneTitle(id);
  document.title = `${zoneTitle(id)} · Butler`;
  setSub(ZONE_SUBS[id] ?? "");
  paintNav(id);
  const host = document.createElement("div");
  host.className = "screen page-host";
  view.replaceChildren(host);
  view.scrollTop = 0;
  try {
    const dispose = await renderZone(host, ctx, id);
    if (seq !== mountSeq) {
      dispose?.();
      return;
    }
    cleanup = dispose;
    if (id === "chat") {
      window.setTimeout(() => autoFocusInput(document.querySelector<HTMLTextAreaElement>("#chat-input")), 240);
    }
  } catch (error) {
    if (seq !== mountSeq) return;
    renderError(error as Error);
  }
}

async function route(): Promise<void> {
  if (!bootstrap) return;
  const id = parseHash();
  if (!id) {
    window.history.replaceState(null, "", `#/${DEFAULT_ZONE}`);
    await mount(DEFAULT_ZONE);
    return;
  }
  if (!isZone(id)) {
    render404();
    return;
  }
  await mount(id);
}

// ── 连接设置（更换令牌 / 网关地址） ─────────────────────────────────

function openConnect(): void {
  const tokenInput = h("input", {
    class: "input",
    type: "password",
    placeholder: "Bearer token",
    value: getToken(),
    autocomplete: "off",
  }) as HTMLInputElement;
  const baseInput = h("input", {
    class: "input",
    type: "text",
    placeholder: "网关地址（同源留空）",
    value: getBase(),
    autocomplete: "off",
  }) as HTMLInputElement;

  const body = h(
    "div",
    { class: "stack" },
    h("p", { class: "muted small", text: "令牌由 butler open 生成（data/api_token），也存在环境变量 BUTLER_API_TOKEN 里。这里只把它存进本机浏览器会话。" }),
    h("label", { class: "field" }, h("span", { class: "field-label", text: "访问令牌" }), tokenInput),
    h("label", { class: "field" }, h("span", { class: "field-label", text: "网关地址（可选）" }), baseInput),
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          class: "btn primary",
          type: "button",
          onclick: async () => {
            setToken(tokenInput.value);
            setBase(baseInput.value);
            closeModal();
            await boot();
          },
        },
        "保存并连接",
      ),
      h(
        "button",
        {
          class: "btn ghost",
          type: "button",
          onclick: async () => {
            const ok = await confirmDialog({
              title: "清除本机令牌？",
              message: "会清掉这个标签页里保存的访问令牌，回到连接页。",
              confirmText: "清除",
              danger: true,
            });
            if (!ok) return;
            closeModal();
            shellHost.logout();
          },
        },
        "清除令牌",
      ),
    ),
  );
  openModal("连接与令牌", body);
  tokenInput.focus();
}

// ── 连接页 / 异常页 ─────────────────────────────────────────────────

function renderError(error: ApiError | Error): void {
  if (cleanup) cleanup();
  cleanup = null;
  current = null;
  appNode.classList.add("disconnected");
  clear(rail);
  titleNode.textContent = "Butler";
  setSub("未连接");
  view.replaceChildren(
    buildConnectPage({
      error,
      onConnect: async () => {
        await boot();
      },
    }),
  );
}

// ── 壳层宿主 ────────────────────────────────────────────────────────

const ctx = {
  get bootstrap(): Bootstrap {
    return bootstrap ?? ({} as Bootstrap);
  },
  navigate: (id: string) => {
    if (!isZone(id)) return;
    if (current === id) {
      // 已在目标页：对话页就聚焦输入框，其它页回到顶部
      if (id === "chat") autoFocusInput(document.querySelector<HTMLTextAreaElement>("#chat-input"));
      else view.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    go(id);
  },
  setSub,
  reloadBootstrap: async () => {
    bootstrap = await call<Bootstrap>("bootstrap");
  },
};

const shellHost: ShellHost = {
  getBootstrap: () => bootstrap,
  jumpTo: (zone) => {
    if (isZone(zone)) go(zone);
  },
  openConnect,
  openLlm: () => {
    if (!bootstrap) return;
    openLlmSettings(ctx, async () => {
      await boot();
    });
  },
  logout: () => {
    clearToken();
    bootstrap = null;
    closeDrawer();
    renderError(new ApiError("已退出登录。用 butler open 重新打开，或在下面填令牌。", "logged_out"));
  },
  refresh: () => {
    void boot();
  },
  zones: () => zones,
};

async function boot(): Promise<void> {
  adoptTokenFromHash();
  renderSkeleton();
  try {
    bootstrap = await call<Bootstrap>("bootstrap");
  } catch (error) {
    renderError(error as Error);
    return;
  }
  let id = parseHash();
  if (!id) {
    window.history.replaceState(null, "", `#/${DEFAULT_ZONE}`);
    id = DEFAULT_ZONE;
  }
  if (!isZone(id)) {
    render404();
    return;
  }
  await mount(id);
  afterBoot(bootstrap);
}

initShell(shellHost);
document.getElementById("btn-refresh")?.addEventListener("click", () => void boot());
document.getElementById("btn-new")?.addEventListener("click", () => {
  if (current === "chat") {
    autoFocusInput(document.querySelector<HTMLTextAreaElement>("#chat-input"));
    return;
  }
  go("chat");
});
brandBtn?.addEventListener("click", () => go("chat"));
window.addEventListener("hashchange", () => {
  if (bootstrap) void route();
});
document.getElementById("modal-close")?.addEventListener("click", closeModal);
document.getElementById("modal")?.addEventListener("click", (event) => {
  const dialog = event.currentTarget as HTMLDialogElement;
  if (event.target === dialog) dialog.close();
});

void boot();
