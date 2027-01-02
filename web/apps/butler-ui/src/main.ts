/**
 * Butler 面板主入口 —— 单屏总览 + 客户端壳层。
 *
 * 主界面：7 个分区由 `screens/unified.ts` 整合进一个 Apple HIG 风格的单屏 bento。
 * 壳层（`shell.ts`）：顶栏搜索 / 通知 / 头像菜单、右侧抽屉（个人中心、通知中心、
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
import { renderUnified, zoneChips } from "./screens/unified";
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

let bootstrap: Bootstrap | null = null;
let cleanup: (() => void) | null = null;
let mountSeq = 0;

const zones = zoneChips();

function paintChips(): void {
  clear(rail);
  for (const zone of zones) {
    rail.append(
      h("button", {
        class: "chip",
        type: "button",
        dataset: { zone: zone.id },
        onclick: () => jumpTo(zone.id),
      }, zone.title),
    );
  }
}

function jumpTo(id: string): void {
  const zone = document.getElementById(`zone-${id}`);
  if (!zone) return;
  zone.scrollIntoView({ behavior: "smooth", block: "start" });
  zone.classList.remove("zone-flash");
  void (zone as HTMLElement).offsetWidth;
  zone.classList.add("zone-flash");
  window.setTimeout(() => zone.classList.remove("zone-flash"), 1200);
  if (id === "chat") {
    const input = zone.querySelector<HTMLTextAreaElement>("#chat-input");
    window.setTimeout(() => autoFocusInput(input), 260);
  }
}

/** 滚动时把当前最靠上的卡片同步到顶栏芯片高亮与 URL hash */
function watchScroll(): void {
  const observer = new IntersectionObserver(
    (entries) => {
      const visible = entries
        .filter((entry) => entry.isIntersecting)
        .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (!visible) return;
      const id = (visible.target as HTMLElement).dataset.zone ?? "today";
      for (const chip of Array.from(rail.querySelectorAll<HTMLElement>(".chip"))) {
        chip.classList.toggle("active", chip.dataset.zone === id);
      }
      if (window.history.replaceState) {
        window.history.replaceState(null, "", `#${id}`);
      }
    },
    { rootMargin: "-96px 0px -55% 0px", threshold: [0.05, 0.25, 0.5] },
  );
  for (const zone of Array.from(document.querySelectorAll<HTMLElement>(".zone"))) {
    observer.observe(zone);
  }
}

function setSub(text: string): void {
  subNode.textContent = text;
}

function renderSkeleton(): void {
  appNode.classList.remove("disconnected");
  paintChips();
  subNode.textContent = "正在载入…";
  view.replaceChildren(buildSkeleton());
}

/** 404 未知分区：不挂主界面，也不启动滚动监听，避免把 hash 改回 #today */
function render404(): void {
  if (cleanup) cleanup();
  cleanup = null;
  appNode.classList.remove("disconnected");
  titleNode.textContent = "Butler";
  setSub("找不到这个页面");
  for (const chip of Array.from(rail.querySelectorAll<HTMLElement>(".chip"))) chip.classList.remove("active");
  view.replaceChildren(
    build404Page((zone) => {
      window.history.replaceState(null, "", `#${zone}`);
      void mount(zone);
    }),
  );
}

async function mount(hashHint?: string): Promise<void> {
  const seq = ++mountSeq;
  if (cleanup) cleanup();
  cleanup = null;
  appNode.classList.remove("disconnected");
  titleNode.textContent = "Butler";
  paintChips();
  const host = document.createElement("div");
  host.className = "screen unified";
  view.replaceChildren(host);
  try {
    const dispose = await renderUnified(host, ctx);
    if (seq !== mountSeq) {
      dispose?.();
      return;
    }
    cleanup = dispose;
    watchScroll();
    const raw = hashHint !== undefined ? hashHint : window.location.hash.replace(/^#\/?/, "");
    const hash = raw.replace(/^#\/?/, "");
    if (hash && zones.some((zone) => zone.id === hash)) {
      window.setTimeout(() => jumpTo(hash), 60);
    } else {
      window.scrollTo({ top: 0 });
    }
  } catch (error) {
    if (seq !== mountSeq) return;
    renderError(error as Error);
  }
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
  navigate: (id: string) => jumpTo(id),
  setSub,
  reloadBootstrap: async () => {
    bootstrap = await call<Bootstrap>("bootstrap");
  },
};

const shellHost: ShellHost = {
  getBootstrap: () => bootstrap,
  jumpTo: (zone) => {
    if (document.getElementById(`zone-${zone}`)) jumpTo(zone);
    else void mount(zone);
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
  setSub(`单屏总览 · ${zones.length} 个分区 · ${bootstrap.version}`);
  const raw = window.location.hash.replace(/^#\/?/, "");
  if (raw && !zones.some((zone) => zone.id === raw)) {
    render404();
    return;
  }
  await mount(raw || undefined);
  afterBoot(bootstrap);
}

initShell(shellHost);
document.getElementById("btn-refresh")?.addEventListener("click", () => void boot());
document.getElementById("modal-close")?.addEventListener("click", closeModal);
document.getElementById("modal")?.addEventListener("click", (event) => {
  const dialog = event.currentTarget as HTMLDialogElement;
  if (event.target === dialog) dialog.close();
});

void boot();
