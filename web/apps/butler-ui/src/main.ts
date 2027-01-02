/**
 * Butler 面板主入口 —— 单屏总览版。
 *
 * 原来的 7 个独立屏幕由 `screens/unified.ts` 整合进一个 Apple HIG 风格的面板：
 * 顶栏是毛玻璃材质 + 分区芯片（点一下滚到对应卡片），下面是 12 栏 bento 网格。
 */

import {
  adoptTokenFromHash,
  ApiError,
  call,
  getBase,
  getToken,
  setBase,
  setToken,
  type Bootstrap,
} from "./api";
import { clear, closeModal, h } from "./ui";
import { renderUnified, zoneChips } from "./screens/unified";
import { autoFocusInput } from "./screens/chat";

const view = document.getElementById("view") as HTMLElement;
const titleNode = document.getElementById("screen-title") as HTMLElement;
const subNode = document.getElementById("screen-sub") as HTMLElement;
const rail = document.getElementById("rail") as HTMLElement;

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

/** 滚动时把当前最靠上的卡片同步到顶栏标题与芯片高亮 */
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
        // 只记录分区锚点，不触发 hashchange 重新挂载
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

async function mount(): Promise<void> {
  const seq = ++mountSeq;
  if (cleanup) cleanup();
  cleanup = null;
  titleNode.textContent = "Butler";
  paintChips();
  // 每次挂载换一个宿主节点：上一轮还在等接口时晚到的渲染，不会撞进新一轮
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
    // 对话卡挂载时会把光标放进输入框，浏览器可能顺手把页面滚下去；默认回顶部
    const hash = window.location.hash.replace(/^#\/?/, "");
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

function renderError(error: ApiError | Error): void {
  const isAuth = error instanceof ApiError && (error.code === "unauthorized" || error.code === "no_token");
  view.replaceChildren(
    h(
      "div",
      { class: "setup" },
      h("h2", { text: isAuth ? "先连上你的 Butler" : "出了点问题" }),
      h("p", { class: "muted", text: error.message }),
      isAuth
        ? h(
            "div",
            { class: "stack" },
            h("p", {
              text: "在终端执行 butler open：它会打印一个带令牌的地址，打开就是这里，不用手抄 token。",
            }),
            h("p", { class: "mono small", text: "butler open" }),
            h("button", { class: "btn primary", type: "button", onclick: openSettings }, "我已经有令牌，手动填"),
          )
        : h("button", { class: "btn", type: "button", onclick: () => void boot() }, "重试"),
    ),
  );
}

function openSettings(): void {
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

  const dialog = document.getElementById("modal") as HTMLDialogElement | null;
  const titleNode2 = document.getElementById("modal-title") as HTMLElement;
  const body = document.getElementById("modal-body") as HTMLElement;
  titleNode2.textContent = "连接设置";
  body.replaceChildren(
    h(
      "div",
      { class: "stack" },
      h("p", { class: "muted small", text: "令牌由 butler open 生成（data/api_token），也存在环境变量 BUTLER_API_TOKEN 里。这里只把它存进本机浏览器。" }),
      tokenInput,
      baseInput,
      h(
        "button",
        {
          class: "btn primary",
          type: "button",
          onclick: async () => {
            setToken(tokenInput.value);
            setBase(baseInput.value);
            if (dialog?.open) dialog.close();
            await boot();
          },
        },
        "保存并连接",
      ),
    ),
  );
  if (dialog && !dialog.open) dialog.showModal();
}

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

async function boot(): Promise<void> {
  adoptTokenFromHash();
  titleNode.textContent = "Butler";
  try {
    bootstrap = await call<Bootstrap>("bootstrap");
  } catch (error) {
    renderError(error as Error);
    return;
  }
  setSub(`单屏总览 · ${zones.length} 个分区 · ${bootstrap.version}`);
  await mount();
}

document.getElementById("btn-refresh")?.addEventListener("click", () => void mount());
document.getElementById("btn-key")?.addEventListener("click", openSettings);
document.getElementById("modal-close")?.addEventListener("click", closeModal);
document.getElementById("modal")?.addEventListener("click", (event) => {
  const dialog = event.currentTarget as HTMLDialogElement;
  if (event.target === dialog) dialog.close();
});

void boot();
