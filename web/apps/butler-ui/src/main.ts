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
import { renderToday, type AppContext } from "./screens/today";
import { renderChat } from "./screens/chat";
import { renderActivity } from "./screens/activity";
import { renderMemory } from "./screens/memory";
import { renderBilling } from "./screens/billing";
import { renderSoftware } from "./screens/software";
import { renderMusic } from "./screens/music";

interface Screen {
  id: string;
  title: string;
  render: (root: HTMLElement, ctx: AppContext) => Promise<() => void>;
}

const SCREENS: Screen[] = [
  { id: "today", title: "今日", render: renderToday },
  { id: "chat", title: "对话", render: renderChat },
  { id: "activity", title: "活动", render: renderActivity },
  { id: "memory", title: "记忆", render: renderMemory },
  { id: "billing", title: "账单", render: renderBilling },
  { id: "software", title: "软件", render: renderSoftware },
  { id: "music", title: "音乐", render: renderMusic },
];

const view = document.getElementById("view") as HTMLElement;
const titleNode = document.getElementById("screen-title") as HTMLElement;
const subNode = document.getElementById("screen-sub") as HTMLElement;
const rail = document.getElementById("rail") as HTMLElement;
const tabbar = document.getElementById("tabbar") as HTMLElement;

let bootstrap: Bootstrap | null = null;
let cleanup: (() => void) | null = null;
let current: string = "today";
let mountSeq = 0;
/** 用户是不是已经自己点过导航了——启动慢的时候别把他选的那屏再顶掉 */
let navigated = false;

function navigate(id: string): void {
  if (!SCREENS.some((screen) => screen.id === id)) return;
  navigated = true;
  if (window.location.hash === `#/${id}`) {
    void mount(id);
    return;
  }
  window.location.hash = `#/${id}`;
}

function setSub(text: string): void {
  subNode.textContent = text;
}

function navItem(screen: Screen, style: "rail" | "tab"): HTMLElement {
  const active = screen.id === current;
  return h(
    "button",
    {
      class: `${style === "rail" ? "rail-item" : "tab-item"}${active ? " active" : ""}`,
      type: "button",
      "aria-current": active ? "page" : undefined,
      onclick: () => navigate(screen.id),
    },
    h("span", { class: "nav-label", text: screen.title }),
  );
}

function paintNav(): void {
  clear(rail);
  clear(tabbar);
  rail.append(...SCREENS.map((screen) => navItem(screen, "rail")));
  tabbar.append(...SCREENS.map((screen) => navItem(screen, "tab")));
}

async function mount(id: string): Promise<void> {
  const screen = SCREENS.find((item) => item.id === id) ?? SCREENS[0];
  const seq = ++mountSeq;
  current = screen.id;
  if (cleanup) cleanup();
  cleanup = null;
  titleNode.textContent = screen.title;
  setSub("");
  paintNav();
  window.scrollTo({ top: 0 });
  // 每次挂载换一个宿主节点：上一屏还在等接口时晚到的渲染，不会把内容塞进这一屏
  const host = document.createElement("div");
  host.className = "screen";
  view.replaceChildren(host);
  try {
    const dispose = await screen.render(host, ctx);
    if (seq !== mountSeq) {
      dispose?.();
      return;
    }
    cleanup = dispose;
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

const ctx: AppContext = {
  get bootstrap() {
    return bootstrap ?? ({} as Bootstrap);
  },
  navigate,
  setSub,
  reloadBootstrap: async () => {
    bootstrap = await call<Bootstrap>("bootstrap");
  },
};

async function boot(): Promise<void> {
  adoptTokenFromHash();
  try {
    bootstrap = await call<Bootstrap>("bootstrap");
  } catch (error) {
    renderError(error as Error);
    return;
  }
  // bootstrap 慢的时候用户可能已经点了别的屏，别用默认屏把他顶回去
  if (navigated) return;
  const hash = window.location.hash.replace(/^#\/?/, "");
  await mount(SCREENS.some((screen) => screen.id === hash) ? hash : "today");
}

document.getElementById("btn-refresh")?.addEventListener("click", () => void mount(current));
document.getElementById("btn-key")?.addEventListener("click", openSettings);
document.getElementById("modal-close")?.addEventListener("click", closeModal);
document.getElementById("modal")?.addEventListener("click", (event) => {
  const dialog = event.currentTarget as HTMLDialogElement;
  if (event.target === dialog) dialog.close();
});
window.addEventListener("hashchange", () => {
  const hash = window.location.hash.replace(/^#\/?/, "");
  if (hash && hash !== current) void mount(hash);
});

void boot();
