/**
 * 客户端壳层：顶栏（搜索 / 通知 / 头像菜单）、右侧抽屉、二次确认、
 * 连接页（登录）、404、首次引导、版本更新提示、帮助/反馈/关于/隐私/更新日志。
 *
 * 只做「界面外壳」：数据全部来自 butler-ui 的真实接口（search / notifications /
 * about / feedback / session）或本机偏好（localStorage），没有写死的假数据。
 */

import {
  call,
  getBase,
  getToken,
  setBase,
  setToken,
  type AboutInfo,
  type ApiError,
  type Bootstrap,
  type FeedbackResult,
  type Notice,
  type NotificationResult,
  type SearchHit,
  type SearchResult,
  type SessionInfo,
} from "./api";
import { clear, closeModal, h, openModal, toast, when } from "./ui";
import { applyPrefs, getPrefs, setPref, type ThemePref } from "./prefs";

export interface ShellHost {
  getBootstrap(): Bootstrap | null;
  jumpTo(zone: string): void;
  openConnect(): void;
  openLlm(): void;
  logout(): void;
  refresh(): void;
  zones(): { id: string; title: string }[];
}

let host: ShellHost;
let aboutCache: AboutInfo | null = null;
let notices: Notice[] = [];

const ICON = {
  search:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.2 4.2"/></svg>',
  bell:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 16.5V11a6 6 0 1 1 12 0v5.5l1.4 1.8H4.6z"/><path d="M10 20.3a2.2 2.2 0 0 0 4 0"/></svg>',
  chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5.5l6.5 6.5L9 18.5"/></svg>',
  shield:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7.5 3v5.5c0 4.6-3.1 8-7.5 9.5-4.4-1.5-7.5-4.9-7.5-9.5V6z"/><path d="M9 12l2.2 2.2L15.3 10"/></svg>',
  device:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="11.5" rx="2.5"/><path d="M8.5 20h7M12 16.5V20"/></svg>',
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="14.5" r="3.5"/><path d="M10.6 12L19 3.6M16 6.6l2.4 2.4M13.5 9l2 2"/></svg>',
  help: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M9.4 9.4a2.8 2.8 0 1 1 4.1 2.5c-.9.5-1.5 1.1-1.5 2.2"/><circle cx="12" cy="17.2" r=".6" fill="currentColor"/></svg>',
  spark:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z"/><path d="M18.5 16.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.2"/><circle cx="12" cy="7.8" r=".7" fill="currentColor"/></svg>',
  history:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 8.9"/><path d="M4.5 4.5v4.4h4.4M12 8v4.3l2.8 1.7"/></svg>',
  logout:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 4.5H6.5A2 2 0 0 0 4.5 6.5v11a2 2 0 0 0 2 2H10"/><path d="M15 8l4 4-4 4M19 12H9.5"/></svg>',
  mail: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5.5" width="17" height="13" rx="3"/><path d="M5 8l7 4.8L19 8"/></svg>',
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="10.5" width="14" height="9.5" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/></svg>',
  doc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 3.5h7l4 4v13h-11z"/><path d="M13.5 3.5v4h4M9 12h6M9 15.5h6"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="11" height="12" rx="2.5"/><path d="M16 8V6.5a2 2 0 0 0-2-2H6.5a2 2 0 0 0-2 2V15a2 2 0 0 0 2 2H8"/></svg>',
  refresh:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3l2.2 2.2"/><path d="M19.5 4.5v4.4h-4.4"/></svg>',
  offline:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4l18 16"/><path d="M8.5 13.5a5.5 5.5 0 0 1 3-1.4M5 10a10 10 0 0 1 4-2.4M15.5 8.4A10 10 0 0 1 19 10"/><circle cx="12" cy="18" r="1" fill="currentColor"/></svg>',
};

function icon(name: keyof typeof ICON): HTMLElement {
  return h("span", { class: "shell-icon", "aria-hidden": "true", html: ICON[name] });
}

// ── 确认框 ──────────────────────────────────────────────────────────

export interface ConfirmOpts {
  title: string;
  message: string;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
}

/** 统一的二次确认：返回 Promise<boolean>，Esc / 点背景 / 取消都算否。 */
export function confirmDialog(opts: ConfirmOpts): Promise<boolean> {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "modal confirm-modal";
    let settled = false;
    const finish = (value: boolean): void => {
      if (settled) return;
      settled = true;
      if (dialog.open) dialog.close();
      dialog.remove();
      resolve(value);
    };
    const cancel = h("button", { class: "btn", type: "button", onclick: () => finish(false) }, opts.cancelText ?? "取消");
    const ok = h(
      "button",
      { class: `btn ${opts.danger ? "danger" : "primary"}`, type: "button", onclick: () => finish(true) },
      opts.confirmText ?? "确认",
    );
    dialog.append(
      h(
        "div",
        { class: "confirm-body" },
        h("h2", { class: "confirm-title", text: opts.title }),
        h("p", { class: "confirm-message", text: opts.message }),
        h("div", { class: "confirm-actions" }, cancel, ok),
      ),
    );
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      finish(false);
    });
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) finish(false);
    });
    document.body.append(dialog);
    dialog.showModal();
    ok.focus();
  });
}

// ── 右侧抽屉 ────────────────────────────────────────────────────────

let drawer: HTMLDialogElement | null = null;
let drawerClose: () => void = () => {};

function ensureDrawer(): HTMLDialogElement {
  if (drawer) return drawer;
  drawer = document.createElement("dialog");
  drawer.className = "drawer";
  drawer.id = "shell-drawer";
  const titleNode = h("h2", { class: "drawer-title", id: "drawer-title" });
  const bodyNode = h("div", { class: "drawer-body", id: "drawer-body" });
  const closeBtn = h(
    "button",
    { class: "icon-btn drawer-close", type: "button", "aria-label": "关闭", onclick: () => closeDrawer() },
    "✕",
  );
  drawer.append(h("header", { class: "drawer-head" }, titleNode, closeBtn), bodyNode);
  drawer.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeDrawer();
  });
  drawer.addEventListener("click", (event) => {
    if (event.target === drawer) closeDrawer();
  });
  document.body.append(drawer);
  return drawer;
}

export function closeDrawer(): void {
  if (drawer?.open) drawer.close();
  drawerClose();
}

export function openDrawer(title: string, content: HTMLElement, onClose?: () => void): void {
  const node = ensureDrawer();
  const titleNode = node.querySelector<HTMLElement>("#drawer-title");
  const bodyNode = node.querySelector<HTMLElement>("#drawer-body");
  if (!titleNode || !bodyNode) return;
  titleNode.textContent = title;
  bodyNode.replaceChildren(content);
  bodyNode.scrollTop = 0;
  drawerClose = onClose ?? (() => {});
  if (!node.open) node.showModal();
}

// ── 设置行 / 开关 / 分段控件（抽屉里复用） ────────────────────────────

function group(title: string, ...children: (HTMLElement | null)[]): HTMLElement {
  return h(
    "section",
    { class: "set-group" },
    h("h3", { class: "set-group-title", text: title }),
    h("div", { class: "set-card" }, ...children.filter((child): child is HTMLElement => Boolean(child))),
  );
}

function row(opts: {
  icon?: keyof typeof ICON;
  tint?: string;
  title: string;
  sub?: string;
  right?: HTMLElement | string;
  onClick?: () => void;
  danger?: boolean;
}): HTMLElement {
  const tag = opts.onClick ? "button" : "div";
  const rightNode =
    typeof opts.right === "string"
      ? h("span", { class: "set-value", text: opts.right })
      : opts.right ?? null;
  return h(
    tag as "button",
    {
      class: `set-row${opts.onClick ? " tappable" : ""}${opts.danger ? " danger" : ""}`,
      type: opts.onClick ? "button" : undefined,
      onclick: opts.onClick,
    },
    opts.icon
      ? h("span", { class: `set-icon tint-${opts.tint ?? "blue"}`, "aria-hidden": "true", html: ICON[opts.icon] })
      : null,
    h(
      "span",
      { class: "set-text" },
      h("span", { class: "set-title", text: opts.title }),
      opts.sub ? h("span", { class: "set-sub", text: opts.sub }) : null,
    ),
    rightNode,
    opts.onClick ? h("span", { class: "set-chevron", "aria-hidden": "true", html: ICON.chevron }) : null,
  );
}

function switchRow(opts: { title: string; sub?: string; checked: boolean; onChange: (value: boolean) => void }): HTMLElement {
  const input = h("input", {
    class: "switch-input",
    type: "checkbox",
    role: "switch",
    "aria-label": opts.title,
  }) as HTMLInputElement;
  input.checked = opts.checked;
  input.addEventListener("change", () => opts.onChange(input.checked));
  return h(
    "label",
    { class: "set-row switch-row" },
    h("span", { class: "set-text" }, h("span", { class: "set-title", text: opts.title }), opts.sub ? h("span", { class: "set-sub", text: opts.sub }) : null),
    h("span", { class: "switch" }, input, h("span", { class: "switch-track", "aria-hidden": "true" })),
  );
}

function segmented<T extends string>(
  options: { value: T; label: string }[],
  value: T,
  onChange: (value: T) => void,
): HTMLElement {
  const wrap = h("div", { class: "segmented", role: "radiogroup" });
  for (const opt of options) {
    const btn = h("button", {
      class: `segmented-item${opt.value === value ? " active" : ""}`,
      type: "button",
      role: "radio",
      "aria-checked": opt.value === value ? "true" : "false",
      text: opt.label,
      onclick: () => {
        for (const item of Array.from(wrap.querySelectorAll<HTMLElement>(".segmented-item"))) {
          const active = item === btn;
          item.classList.toggle("active", active);
          item.setAttribute("aria-checked", active ? "true" : "false");
        }
        onChange(opt.value);
      },
    });
    wrap.append(btn);
  }
  return wrap;
}

// ── 全局搜索 ────────────────────────────────────────────────────────

const STATIC_HELP_HITS: { id: string; title: string; detail: string; topic: string; words: string }[] = [
  { id: "help-start", title: "怎么开始用 Butler", detail: "接模型 → 让它动手前先问你 → 交代第一件事", topic: "start", words: "开始 入门 上手 首次 引导 onboarding" },
  { id: "help-llm", title: "接一个模型（API Key 放哪）", detail: "Key 只写本机 .env（0600），页面只显示前 4 位", topic: "llm", words: "模型 key api deepseek openai 配置 服务商" },
  { id: "help-confirm", title: "确认卡：允许 / 不要 / 看上下文", detail: "改文件、执行命令、花钱前会先入队等你点头", topic: "confirm", words: "确认 审批 允许 拒绝 风险 权限" },
  { id: "help-rate", title: "朗读语速进度条", detail: "0.500–2.000 倍，步进 0.005，显示三位小数", topic: "rate", words: "语速 朗读 声音 进度条 0.005 tts" },
  { id: "help-schedule", title: "定时任务怎么建、在哪看运行记录", detail: "活动卡片里新建；到点自动跑并留证据", topic: "schedule", words: "定时 任务 计划 日程 运行 提醒" },
  { id: "help-token", title: "令牌与连接（butler open）", detail: "令牌只存在 sessionStorage，关掉标签页就清掉", topic: "token", words: "令牌 登录 连接 token 网关 扫码 密码 退出" },
  { id: "help-privacy", title: "数据存在哪、会不会上传", detail: "全部在本机 data/，没有遥测；模型请求直达服务商", topic: "privacy", words: "隐私 数据 上传 遥测 删除 备份 协议" },
  { id: "help-uninstall", title: "卸载软件与隔离区还原", detail: "先挪进隔离区（同一块盘不占双份），确认后再彻底删", topic: "uninstall", words: "卸载 软件 隔离区 还原 注册表 清理" },
  { id: "help-offline", title: "连不上网关 / 令牌失效怎么办", detail: "确认 butler 在跑、地址填对，再用 butler open 重开", topic: "offline", words: "连不上 网络 离线 错误 401 403 404 重试" },
  { id: "help-keys", title: "快捷键一览", detail: "⌘K / Ctrl+K 搜索，Esc 关闭弹层，Enter 发送", topic: "keys", words: "快捷键 键盘 搜索 esc enter 命令面板" },
];

function helpHitToNode(item: (typeof STATIC_HELP_HITS)[number]): HTMLElement {
  return resultRow({
    kind: "help",
    title: item.title,
    detail: item.detail,
    tag: "帮助",
    onClick: () => {
      closeModal();
      openHelp(item.topic);
    },
  });
}

function resultRow(opts: { kind: string; title: string; detail: string; tag: string; onClick: () => void }): HTMLElement {
  const ICON_BY_KIND: Record<string, keyof typeof ICON> = {
    memory: "spark",
    activity: "history",
    task: "history",
    software: "device",
    help: "help",
    zone: "chevron",
  };
  return h(
    "button",
    { class: "search-hit", type: "button", onclick: opts.onClick },
    h("span", { class: `search-hit-icon kind-${opts.kind}`, "aria-hidden": "true", html: ICON[ICON_BY_KIND[opts.kind] ?? "search"] }),
    h(
      "span",
      { class: "search-hit-text" },
      h("span", { class: "search-hit-title", text: opts.title }),
      opts.detail ? h("span", { class: "search-hit-detail", text: opts.detail }) : null,
    ),
    h("span", { class: "search-hit-tag", text: opts.tag }),
  );
}

let searchSeq = 0;

export function openSearch(initial = ""): void {
  const input = h("input", {
    class: "search-input",
    type: "search",
    placeholder: "搜记忆、活动、定时任务、软件、帮助…",
    "aria-label": "全局搜索",
    autocomplete: "off",
    spellcheck: "false",
  }) as HTMLInputElement;
  input.value = initial;
  const meta = h("p", { class: "search-meta muted small" });
  const results = h("div", { class: "search-results" });

  const firstHit = (): HTMLElement | null => results.querySelector<HTMLElement>(".search-hit");

  const renderStatic = (query: string): HTMLElement[] => {
    const q = query.trim().toLowerCase();
    const nodes: HTMLElement[] = [];
    if (!q) {
      const zones = h("div", { class: "search-zones" });
      for (const zone of host.zones()) {
        zones.append(
          h("button", {
            class: "chip",
            type: "button",
            text: zone.title,
            onclick: () => {
              closeModal();
              host.jumpTo(zone.id);
            },
          }),
        );
      }
      nodes.push(h("div", { class: "search-group" }, h("h3", { class: "search-group-title", text: "快速前往" }), zones));
      return nodes;
    }
    const zoneHits = host.zones().filter((zone) => zone.title.toLowerCase().includes(q));
    if (zoneHits.length) {
      nodes.push(
        h(
          "div",
          { class: "search-group" },
          h("h3", { class: "search-group-title", text: "分区" }),
          ...zoneHits.map((zone) =>
            resultRow({
              kind: "zone",
              title: zone.title,
              detail: "滚动到这个分区",
              tag: "分区",
              onClick: () => {
                closeModal();
                host.jumpTo(zone.id);
              },
            }),
          ),
        ),
      );
    }
    const helps = STATIC_HELP_HITS.filter((item) => item.title.toLowerCase().includes(q) || item.words.includes(q) || item.detail.toLowerCase().includes(q));
    if (helps.length) {
      nodes.push(
        h(
          "div",
          { class: "search-group" },
          h("h3", { class: "search-group-title", text: "帮助" }),
          ...helps.slice(0, 4).map(helpHitToNode),
        ),
      );
    }
    return nodes;
  };

  const paint = async (): Promise<void> => {
    const query = input.value.trim();
    const seq = ++searchSeq;
    const staticNodes = renderStatic(query);
    results.replaceChildren();
    if (!query) {
      meta.textContent = "输入关键词开始搜索；也可搜“隐私”“语速”这类帮助词条。";
      results.append(...staticNodes);
      return;
    }
    meta.textContent = "搜索中…";
    let data: SearchResult | null = null;
    try {
      data = await call<SearchResult>("search", { query });
    } catch (error) {
      if (seq !== searchSeq) return;
      meta.textContent = "";
      results.replaceChildren(...staticNodes);
      results.append(
        h("div", { class: "search-error" }, h("p", { class: "muted small", text: `连不上网关：${(error as Error).message}` })),
      );
      return;
    }
    if (seq !== searchSeq) return;
    const groups = data.groups ?? [];
    const total = data.total ?? 0;
    const empty = total === 0 && staticNodes.length === 0;
    meta.textContent = empty ? "" : `共 ${total + staticNodes.reduce((n, node) => n + node.querySelectorAll(".search-hit").length, 0)} 条结果`;
    results.replaceChildren(...staticNodes);
    for (const group of groups) {
      results.append(
        h(
          "div",
          { class: "search-group" },
          h("h3", { class: "search-group-title", text: group.title }),
          ...group.items.map((hit: SearchHit) =>
            resultRow({
              kind: hit.kind,
              title: hit.title,
              detail: hit.detail,
              tag: group.title,
              onClick: () => {
                closeModal();
                if (hit.zone) host.jumpTo(hit.zone);
              },
            }),
          ),
        ),
      );
    }
    if (empty) {
      meta.textContent = "";
      results.append(
        h(
          "div",
          { class: "search-empty" },
          h("strong", { text: `没有找到“${query}”` }),
          h("p", { class: "muted small", text: "换个更短的关键词试试，比如“下载”“隐私”“定时”。" }),
        ),
      );
    }
  };

  let timer = 0;
  input.addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => void paint(), 160);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      const first = firstHit();
      if (first) first.click();
    }
  });

  const body = h(
    "div",
    { class: "search-panel" },
    h("div", { class: "search-field" }, icon("search"), input, h("kbd", { class: "search-kbd", text: "esc" })),
    meta,
    results,
  );

  openModal("搜索", body);
  window.setTimeout(() => {
    input.focus();
    void paint();
  }, 30);
}

// ── 通知中心 ────────────────────────────────────────────────────────

function noticeAllowed(notice: Notice): boolean {
  const prefs = getPrefs();
  if (notice.kind === "approval") return prefs.notifyApproval;
  if (notice.kind === "task") return prefs.notifyTask;
  if (notice.kind === "setup") return prefs.notifySetup;
  return true;
}

function bellDot(): HTMLElement | null {
  return document.getElementById("bell-dot");
}

export async function refreshNotifications(): Promise<void> {
  try {
    const data = await call<NotificationResult>("notifications");
    notices = data.items ?? [];
  } catch {
    notices = [];
  }
  const prefs = getPrefs();
  const unread = notices.filter((notice) => noticeAllowed(notice) && (notice.at || 0) * 1000 > prefs.notifReadAt).length;
  const dot = bellDot();
  const bell = document.getElementById("btn-bell");
  if (dot) {
    dot.hidden = unread === 0;
    dot.textContent = unread > 9 ? "9+" : String(unread);
  }
  if (bell) {
    bell.setAttribute("aria-label", unread ? `通知（${unread} 条未读）` : "通知");
    bell.title = unread ? `通知 · ${unread} 条未读` : "通知";
  }
}

export function openNotifications(): void {
  const body = h("div", { class: "drawer-stack" });
  const rerender = async (): Promise<void> => {
    body.replaceChildren(h("p", { class: "muted small", text: "正在读取通知…" }));
    let items: Notice[] = notices;
    try {
      const data = await call<NotificationResult>("notifications");
      items = data.items ?? [];
      notices = items;
    } catch (error) {
      body.replaceChildren(
        h(
          "div",
          { class: "zone-error" },
          h("strong", { text: "通知暂时读不到" }),
          h("p", { class: "muted small", text: (error as Error).message }),
          h("button", { class: "btn small", type: "button", onclick: () => void rerender() }, "重试"),
        ),
      );
      return;
    }
    const readAt = getPrefs().notifReadAt;
    const visible = items.filter(noticeAllowed);
    if (!visible.length) {
      body.replaceChildren(
        h(
          "div",
          { class: "drawer-empty" },
          icon("bell"),
          h("strong", { text: "没有新消息" }),
          h("p", { class: "muted small", text: "等你确认的动作、失败的定时任务、还没接上的模型，都会出现在这里。" }),
        ),
      );
    } else {
      body.replaceChildren(
        h(
          "div",
          { class: "notice-list" },
          ...visible.map((notice) => {
            const unread = (notice.at || 0) * 1000 > readAt;
            return h(
              "button",
              {
                class: `notice-row tone-${notice.tone}${unread ? " unread" : ""}`,
                type: "button",
                onclick: () => {
                  closeDrawer();
                  if (notice.action === "llm") host.openLlm();
                  else if (notice.zone) host.jumpTo(notice.zone);
                },
              },
              h("span", { class: "notice-dot", "aria-hidden": "true" }),
              h(
                "span",
                { class: "notice-text" },
                h("span", { class: "notice-title", text: notice.title }),
                notice.detail ? h("span", { class: "notice-detail", text: notice.detail }) : null,
                h("span", { class: "notice-time", text: when(notice.at) }),
              ),
              h("span", { class: "set-chevron", "aria-hidden": "true", html: ICON.chevron }),
            );
          }),
        ),
      );
    }
    // 打开抽屉即视为已读：只影响铃铛红点与下次进入的未读样式
    setPref("notifReadAt", Date.now());
    void refreshNotifications();
    const footer = h(
      "div",
      { class: "drawer-footer" },
      h("button", { class: "btn ghost small", type: "button", text: "通知设置", onclick: () => openProfile("notifications") }),
    );
    body.append(footer);
  };
  openDrawer("通知中心", body);
  void rerender();
}


// ── 设备 / 浏览器识别（只用于展示，不指纹识别） ─────────────────────

function browserName(ua: string): string {
  if (/Edg\//.test(ua)) return "Edge";
  if (/OPR\//.test(ua)) return "Opera";
  if (/Firefox\//.test(ua)) return "Firefox";
  if (/Chrome\//.test(ua) && !/Chromium/.test(ua)) return "Chrome";
  if (/Safari\//.test(ua)) return "Safari";
  return "浏览器";
}

function osName(ua: string): string {
  if (/Windows/.test(ua)) return "Windows";
  if (/Android/.test(ua)) return "Android";
  if (/iPhone|iPad|iPod/.test(ua)) return "iOS";
  if (/Mac OS X|Macintosh/.test(ua)) return "macOS";
  if (/Linux/.test(ua)) return "Linux";
  return "未知系统";
}

function tokenHint(): string {
  const token = getToken();
  if (!token) return "未设置";
  if (token.length <= 6) return "••••••";
  return `••••••${token.slice(-4)}`;
}

function copyText(text: string): void {
  const fallback = (): void => {
    openModal(
      "复制这段文本",
      h(
        "div",
        { class: "stack" },
        h("pre", { class: "detail copy-block", text }),
        h("p", { class: "muted small", text: "浏览器不允许自动读写剪贴板时，手动全选复制即可。" }),
      ),
    );
  };
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).then(
      () => toast("已复制到剪贴板"),
      () => fallback(),
    );
  } else {
    fallback();
  }
}

function diagnosticText(info: AboutInfo | null, session: SessionInfo | null): string {
  const lines = [
    `Butler ${info?.version ?? host.getBootstrap()?.version ?? "unknown"}${info?.build?.commit ? ` (${info.build.commit}${info.build.date ? " · " + info.build.date : ""})` : ""}`,
    `platform: ${info?.platform ?? session?.platform ?? "unknown"}`,
    `hostname: ${info?.hostname ?? session?.hostname ?? "unknown"}`,
    `python: ${info?.python ?? session?.python ?? "unknown"}`,
    `browser: ${navigator.userAgent}`,
    `screen: ${window.screen.width}×${window.screen.height} @${window.devicePixelRatio || 1}x`,
    `language: ${navigator.language}`,
  ];
  return lines.join("\n");
}

// ── 个人中心 / 设置 ─────────────────────────────────────────────────

export function openProfile(focus?: "notifications"): void {
  const prefs = getPrefs();
  const bootstrap = host.getBootstrap();
  const body = h("div", { class: "drawer-stack profile" });

  const hostnameNode = h("p", { class: "profile-name", text: bootstrap ? "本机" : "Butler" });
  const connNode = h("span", { class: "profile-status" }, h("i", { class: "status-dot ok" }), "已连接");
  const deviceLine = h("p", { class: "profile-sub muted small", text: `${osName(navigator.userAgent)} · ${browserName(navigator.userAgent)}` });

  body.append(
    h(
      "section",
      { class: "profile-hero" },
      h("span", { class: "avatar avatar-lg", "aria-hidden": "true", text: "B" }),
      h("div", { class: "profile-hero-text" }, hostnameNode, deviceLine),
      connNode,
    ),
  );

  // 账号与安全
  const browserSession = `${osName(navigator.userAgent)} · ${browserName(navigator.userAgent)} · ${window.screen.width}×${window.screen.height}`;
  body.append(
    group(
      "账号与安全",
      row({ icon: "device", tint: "blue", title: "当前设备", sub: browserSession }),
      row({ icon: "key", tint: "orange", title: "访问令牌", sub: `只存在本机浏览器会话（${tokenHint()}）`, right: "更换", onClick: () => host.openConnect() }),
      row({ icon: "shield", tint: "green", title: "登录方式", sub: "本机令牌 · butler open 生成，不经过任何账号服务器", right: "本机模式" }),
      row({
        icon: "logout",
        tint: "red",
        title: "退出登录 / 切换令牌",
        sub: "清掉本机浏览器里的令牌，回到连接页",
        danger: true,
        onClick: async () => {
          const ok = await confirmDialog({
            title: "退出登录？",
            message: "会清掉这个标签页里保存的访问令牌，下次需要重新用 butler open 打开，或手动填令牌。",
            confirmText: "退出登录",
            danger: true,
          });
          if (!ok) return;
          closeDrawer();
          host.logout();
        },
      }),
    ),
  );

  // 偏好设置
  const appearance = segmented<ThemePref>(
    [
      { value: "system", label: "跟随系统" },
      { value: "light", label: "浅色" },
      { value: "dark", label: "深色" },
    ],
    prefs.theme,
    (value) => {
      setPref("theme", value);
      toast(value === "system" ? "外观已跟随系统" : `外观已切到${value === "dark" ? "深色" : "浅色"}`);
    },
  );
  const notifGroup = group(
    "偏好设置",
    h(
      "div",
      { class: "set-row stack-row" },
      h("span", { class: "set-text" }, h("span", { class: "set-title", text: "外观" }), h("span", { class: "set-sub", text: "跟随系统，或固定浅色 / 深色" })),
      appearance,
    ),
    switchRow({
      title: "减少动态效果",
      sub: "关闭界面过渡与骨架微光",
      checked: prefs.reduceMotion,
      onChange: (value) => {
        setPref("reduceMotion", value);
        toast(value ? "已减少动态效果" : "已恢复动态效果");
      },
    }),
    row({ icon: "info", tint: "gray", title: "语言", sub: "界面语言跟随系统 · 当前为简体中文", right: "简体中文" }),
    h("div", { class: "set-divider" }),
    switchRow({
      title: "等待确认的通知",
      sub: "有动作等你点头时提醒，并在铃铛上计数",
      checked: prefs.notifyApproval,
      onChange: (value) => {
        setPref("notifyApproval", value);
        void refreshNotifications();
      },
    }),
    switchRow({
      title: "定时任务失败的通知",
      sub: "到点跑的任务没做成时提醒",
      checked: prefs.notifyTask,
      onChange: (value) => {
        setPref("notifyTask", value);
        void refreshNotifications();
      },
    }),
    switchRow({
      title: "配置提醒",
      sub: "还没接上模型、花费上限未设等上手提醒",
      checked: prefs.notifySetup,
      onChange: (value) => {
        setPref("notifySetup", value);
        void refreshNotifications();
      },
    }),
  );
  body.append(notifGroup);

  // 设备与会话（真实接口，异步填充）
  const sessionList = h("div", { class: "session-list" }, h("p", { class: "muted small", text: "正在读取本机会话…" }));
  body.append(
    group(
      "设备与会话",
      sessionList,
    ),
  );

  // 支持与关于
  body.append(
    group(
      "支持与关于",
      row({ icon: "help", tint: "blue", title: "帮助中心", sub: "上手、语速、确认卡、快捷键与常见问题", onClick: () => openHelp() }),
      row({ icon: "mail", tint: "green", title: "反馈与建议", sub: "写到本机 data/feedback.jsonl，或去 GitHub Issues", onClick: () => openFeedback() }),
      row({ icon: "history", tint: "purple", title: "更新日志", sub: "每个版本用户能感知到的变化", onClick: () => void openChangelog() }),
      row({ icon: "doc", tint: "gray", title: "关于 Butler", sub: `版本 v${bootstrap?.version ?? "…"} · 构建与运行环境`, onClick: () => void openAbout() }),
      row({ icon: "lock", tint: "gray", title: "隐私说明", sub: "本地优先、无遥测、数据目录说明", onClick: () => openLegal("privacy") }),
      row({ icon: "doc", tint: "gray", title: "用户协议", sub: "开源许可与使用边界", onClick: () => openLegal("terms") }),
    ),
  );

  const dataLine = h("p", { class: "profile-path muted small" });
  if (bootstrap?.paths) {
    dataLine.textContent = `数据目录 ${bootstrap.paths.data}`;
  }
  body.append(dataLine);

  openDrawer("个人中心", body);

  if (focus === "notifications") {
    window.setTimeout(() => notifGroup.scrollIntoView({ behavior: "smooth", block: "center" }), 120);
  }

  // 拉会话信息（顺带把本浏览器登记进「最近会话」）
  void (async () => {
    try {
      const info = await call<SessionInfo>("session", {
        client: {
          id: getPrefs().clientId,
          ua: navigator.userAgent,
          platform: `${osName(navigator.userAgent)} · ${browserName(navigator.userAgent)}`,
          screen: `${window.screen.width}×${window.screen.height}`,
        },
      });
      hostnameNode.textContent = info.hostname || "本机";
      deviceLine.textContent = `${browserName(navigator.userAgent)} · ${osName(navigator.userAgent)} · Butler v${info.version}`;
      sessionList.replaceChildren();
      const sessions = [...(info.sessions ?? [])].sort((a, b) => (b.last_seen || 0) - (a.last_seen || 0));
      if (!sessions.length) {
        sessionList.append(h("p", { class: "muted small", text: "还没有登记过浏览器会话。" }));
      }
      for (const session of sessions) {
        const current = session.id === getPrefs().clientId;
        sessionList.append(
          h(
            "div",
            { class: `session-row${current ? " current" : ""}` },
            h("span", { class: "set-icon tint-blue", "aria-hidden": "true", html: ICON.device }),
            h(
              "span",
              { class: "set-text" },
              h("span", { class: "set-title", text: `${session.platform || browserName(session.ua || "")}` }),
              h("span", { class: "set-sub", text: `${session.screen || "未知屏幕"} · 最近活跃 ${when(session.last_seen)}` }),
            ),
            current ? h("span", { class: "pill accent-pill", text: "当前设备" }) : null,
          ),
        );
      }
      sessionList.append(
        h("div", { class: "session-foot" },
          h("p", { class: "muted small", text: "只记录最近 8 个连过面板的浏览器，存在本机 data/ui_sessions.json，不上传。" }),
          h(
            "button",
            {
              class: "btn ghost small",
              type: "button",
              onclick: async () => {
                const btn = sessionList.querySelector<HTMLButtonElement>(".session-foot .btn");
                if (btn) btn.disabled = true;
                await call("session", {
                  client: {
                    id: getPrefs().clientId,
                    ua: navigator.userAgent,
                    platform: `${osName(navigator.userAgent)} · ${browserName(navigator.userAgent)}`,
                    screen: `${window.screen.width}×${window.screen.height}`,
                  },
                }).catch(() => null);
                openProfile();
              },
            },
            "刷新会话",
          ),
        ),
      );
    } catch {
      sessionList.replaceChildren(h("p", { class: "muted small", text: "会话信息暂时读不到，不影响其它设置。" }));
    }
  })();
}

// ── 帮助中心 ────────────────────────────────────────────────────────

interface HelpEntry {
  id: string;
  topic: string;
  title: string;
  body: string;
}

const HELP_ENTRIES: HelpEntry[] = [
  {
    id: "start",
    topic: "start",
    title: "第一次用 Butler，先做什么？",
    body: "1）接一个模型：右上角头像 → 个人中心 → 更换令牌旁边的「帮助」可以找到入口，或在今日卡片的清单里点「填 key」。2）发第一件事：在对话卡输入一句话，或点一条开场建议。3）会改文件的动作会先弹确认卡，点「允许」才会执行。4）想要它到点自己干活，到活动卡新建一条定时任务。",
  },
  {
    id: "llm",
    topic: "llm",
    title: "接一个模型：Key 存在哪里？",
    body: "Key 只写进本机仓库根的 .env 文件（权限 0600），页面永远只显示前 4 位。保存后立即生效，不用重启网关。支持的服务商在「接一个模型」弹层的下拉框里都能看到；也可以在终端跑 butler config 配置，两条路径写的是同一个 .env。",
  },
  {
    id: "confirm",
    topic: "confirm",
    title: "确认卡：允许、不要、看上下文",
    body: "改文件、执行命令、花钱这类动作不会直接做，而是先入队等你点头，卡片上会写清楚风险标签和理由。「允许」放行这一步；「不要」会让它停下并记下原因；「看上下文」展开将要执行的具体参数。无人值守时超时按拒绝处理，超时秒数在网关配置里。",
  },
  {
    id: "rate",
    topic: "rate",
    title: "朗读语速进度条怎么调？",
    body: "在 TUI 的设置 → 语音页，语速是进度条式滑块：范围 0.500–2.000 倍，步进 0.005，屏幕显示三位小数（例如 1.000、1.375）。左右方向键微调一步，PageUp / PageDown 大跳，Home / End 到两端。",
  },
  {
    id: "schedule",
    topic: "schedule",
    title: "定时任务：在哪建、怎么看结果？",
    body: "在「活动」卡片的定时任务区点「新建」，填名称、时间与要它做什么。到点自动运行，运行记录与证据会出现在活动时间线；失败会在通知中心提醒。可以暂停、立即跑一次、删除；删除只是停用，历史记录还在。",
  },
  {
    id: "token",
    topic: "token",
    title: "令牌与连接：butler open 是什么？",
    body: "Butler 是本地单用户工具，没有云端账号，所以没有注册、找回密码或第三方登录。在终端执行 butler open 会打开浏览器并带上访问令牌；令牌只存 sessionStorage，关掉标签页就没了。换浏览器或换设备，重新执行一次 butler open 即可。也可以在个人中心里更换或退出当前令牌。",
  },
  {
    id: "privacy",
    topic: "privacy",
    title: "我的数据存在哪？会被上传吗？",
    body: "全部在本机：记忆在 data/butler_memory，用量账本、反馈与会话记录都在 data/。没有遥测和统计上报；对话与模型请求只发往你自己配置的模型服务商。可以随时在「软件」卡片把不再需要的程序送进隔离区，也可以直接备份或删除 data 目录。",
  },
  {
    id: "uninstall",
    topic: "uninstall",
    title: "卸载软件与隔离区还原",
    body: "在「软件」卡片搜到要卸载的程序，先看卸载计划：会列出要动的文件与注册表项，逐项勾选确认。被移除的文件先挪进隔离区（同一块盘上不占双份），误删了可以在隔离区记录里点还原；确认不需要了再彻底删除。",
  },
  {
    id: "offline",
    topic: "offline",
    title: "连不上网关、令牌失效或页面不存在？",
    body: "连不上：确认终端里的 butler 还在运行，网关地址填对（同源就留空），网络恢复后点重试。令牌失效：重新运行 butler open，或在连接页粘贴新令牌。404：链接里的分区名可能写错了，回今日页重新选分区即可。",
  },
  {
    id: "keys",
    topic: "keys",
    title: "键盘快捷键",
    body: "⌘K 或 Ctrl+K：打开全局搜索；Esc：关闭当前弹层或抽屉；Enter：发送对话消息 / 打开搜索结果第一项；Shift+Enter：对话输入换行。TUI 里：? 打开快捷键浮层，/help 列出全部命令，/view 切换视图，esc 返回。",
  },
];

const KEY_ROWS: [string, string][] = [
  ["⌘K / Ctrl+K", "打开全局搜索"],
  ["Esc", "关闭弹窗、抽屉或搜索"],
  ["Enter", "发送对话 / 打开搜索结果第一项"],
  ["Shift + Enter", "对话输入换行"],
  ["?", "TUI：快捷键浮层"],
  ["/help · /view", "TUI：命令总览 / 切换视图"],
];

const CMD_ROWS: [string, string][] = [
  ["butler open", "打开网页面板并自动带上访问令牌"],
  ["butler config", "配置模型 Key、网关令牌与各项开关"],
  ["butler --help", "查看全部终端子命令"],
];

function helpArticle(entry: HelpEntry, open: boolean): HTMLElement {
  const details = h("details", { class: "faq", id: `faq-${entry.id}` }) as HTMLDetailsElement;
  details.open = open;
  details.append(
    h("summary", { class: "faq-q" }, h("span", { text: entry.title }), h("span", { class: "faq-chevron", "aria-hidden": "true", html: ICON.chevron })),
    h("p", { class: "faq-a", text: entry.body }),
  );
  return details;
}

export function openHelp(topic?: string): void {
  const body = h("div", { class: "drawer-stack help" });
  const list = h("div", { class: "faq-list" });
  const filterInput = h("input", {
    class: "input help-search",
    type: "search",
    placeholder: "搜帮助：语速、隐私、令牌、卸载…",
    "aria-label": "搜索帮助",
  }) as HTMLInputElement;

  const paint = (): void => {
    const q = filterInput.value.trim().toLowerCase();
    clear(list);
    const matched = HELP_ENTRIES.filter((entry) => !q || entry.title.toLowerCase().includes(q) || entry.body.toLowerCase().includes(q));
    if (!matched.length) {
      list.append(h("p", { class: "muted small", text: `没有找到“${filterInput.value.trim()}”相关的帮助，可以在反馈里告诉我们。` }));
      return;
    }
    for (const entry of matched) list.append(helpArticle(entry, Boolean(topic && entry.topic === topic)));
  };

  filterInput.addEventListener("input", paint);
  paint();

  body.append(
    h(
      "div",
      { class: "help-hero" },
      h("span", { class: "avatar avatar-md", "aria-hidden": "true", text: "?" }),
      h("div", {}, h("h3", { text: "帮助中心" }), h("p", { class: "muted small", text: "上手、常用功能、数据与隐私、故障排查" })),
    ),
    filterInput,
    list,
    h("h3", { class: "set-group-title", text: "快捷键" }),
    h(
      "div",
      { class: "set-card" },
      ...KEY_ROWS.map(([key, what]) => h("div", { class: "kv-row" }, h("kbd", { class: "kv-key", text: key }), h("span", { class: "kv-val", text: what }))),
    ),
    h("h3", { class: "set-group-title", text: "终端命令" }),
    h(
      "div",
      { class: "set-card" },
      ...CMD_ROWS.map(([cmd, what]) =>
        h("div", { class: "kv-row" }, h("code", { class: "kv-cmd", text: cmd }), h("span", { class: "kv-val", text: what })),
      ),
    ),
    h(
      "div",
      { class: "drawer-footer" },
      h("button", { class: "btn ghost small", type: "button", text: "还有问题？去反馈", onclick: () => openFeedback() }),
    ),
  );
  openDrawer("帮助中心", body);
  if (topic) {
    window.setTimeout(() => {
      const target = document.getElementById(`faq-${topic}`);
      target?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 120);
  }
}

// ── 反馈与客服 ──────────────────────────────────────────────────────

export function openFeedback(): void {
  const body = h("div", { class: "drawer-stack feedback" });
  let category: "bug" | "idea" | "other" = "bug";
  const formNode = h("div", { class: "stack" });

  const renderForm = (): void => {
    const area = h("textarea", {
      class: "input feedback-text",
      rows: 6,
      maxlength: 3800,
      placeholder: category === "bug" ? "发生了什么？你本来想做什么？" : category === "idea" ? "你想要什么功能？现在哪里不方便？" : "想说的话写在这里…",
      "aria-label": "反馈内容",
    }) as HTMLTextAreaElement;
    const counter = h("span", { class: "muted small", text: "0 / 4000" });
    area.addEventListener("input", () => {
      counter.textContent = `${area.value.length} / 4000`;
    });
    const submit = h("button", { class: "btn primary", type: "button" }, "提交反馈") as HTMLButtonElement;
    submit.addEventListener("click", async () => {
      const message = area.value.trim();
      if (message.length < 2) {
        toast("写两句再提交吧", "bad");
        area.focus();
        return;
      }
      submit.disabled = true;
      try {
        const result = await call<FeedbackResult>("feedback", { category, message, page: "panel" });
        renderDone(result, message);
      } catch (error) {
        toast((error as Error).message, "bad");
        submit.disabled = false;
      }
    });
    formNode.replaceChildren(
      segmented(
        [
          { value: "bug", label: "遇到问题" },
          { value: "idea", label: "功能建议" },
          { value: "other", label: "其他" },
        ],
        category,
        (value) => {
          category = value as "bug" | "idea" | "other";
          renderForm();
        },
      ),
      h("div", { class: "feedback-field" }, area, h("div", { class: "feedback-foot" }, counter, submit)),
      h("p", { class: "muted small", text: "反馈只追加到本机 data/feedback.jsonl，不会上传；需要开发者看到时，请复制诊断信息到 GitHub Issues。" }),
    );
  };

  const renderDone = (result: FeedbackResult, message: string): void => {
    formNode.replaceChildren(
      h(
        "div",
        { class: "feedback-done" },
        h("span", { class: "done-mark", "aria-hidden": "true", text: "✓" }),
        h("strong", { text: "已收到，写在本机了" }),
        h("p", { class: "muted small", text: `编号 #${result.id} · ${result.path}` }),
        h("pre", { class: "detail copy-block", text: message }),
        h(
          "div",
          { class: "card-actions" },
          h("button", { class: "btn small", type: "button", text: "再写一条", onclick: () => { renderForm(); } }),
          h("button", { class: "btn ghost small", type: "button", text: "复制诊断信息", onclick: () => copyText(diagnosticText(aboutCache, null)) }),
        ),
      ),
    );
  };

  const feedbackTone =
    "提供反馈前，可以先看看「帮助中心」是否已经有答案。遇到无法在本机解决的问题，可带上诊断信息到 GitHub Issues 提报。";
  body.append(
    h(
      "div",
      { class: "help-hero" },
      h("span", { class: "avatar avatar-md green", "aria-hidden": "true", text: "✉" }),
      h("div", {}, h("h3", { text: "反馈与建议" }), h("p", { class: "muted small", text: "本机记录 · 不经过第三方" })),
    ),
    h("p", { class: "muted small", text: feedbackTone }),
    formNode,
    h(
      "div",
      { class: "drawer-footer split" },
      h("button", { class: "btn ghost small", type: "button", text: "帮助中心", onclick: () => openHelp() }),
      h("button", { class: "btn ghost small", type: "button", text: "复制诊断信息", onclick: () => copyText(diagnosticText(aboutCache, null)) }),
    ),
  );
  renderForm();
  openDrawer("反馈与建议", body);
}

// ── 关于 / 更新日志 / 隐私 / 协议 ───────────────────────────────────

async function loadAbout(force = false): Promise<AboutInfo | null> {
  if (aboutCache && !force) return aboutCache;
  try {
    const data = await call<AboutInfo>("about");
    if (!data || typeof data.version !== "string" || !Array.isArray(data.changelog)) return null;
    aboutCache = data;
    return aboutCache;
  } catch {
    return null;
  }
}

export async function openAbout(): Promise<void> {
  const body = h("div", { class: "drawer-stack about" }, h("p", { class: "muted small", text: "正在读取版本信息…" }));
  openDrawer("关于 Butler", body);
  const info = await loadAbout(true);
  body.replaceChildren();
  if (!info) {
    body.append(h("p", { class: "muted small", text: "读不到版本信息：网关可能没在运行。" }));
    return;
  }
  const current = host.getBootstrap()?.version ?? info.version;
  body.append(
    h(
      "div",
      { class: "about-hero" },
      h("span", { class: "brand-orb", "aria-hidden": "true" }),
      h("h3", { class: "about-name", text: info.name }),
      h("p", { class: "about-version", text: `版本 ${info.version}` }),
      h("p", { class: "muted small", text: `本地优先的桌面助手 · ${info.license} 许可` }),
    ),
    group(
      "版本与构建",
      row({ title: "当前版本", right: `v${current}` }),
      row({ title: "构建", right: info.build?.commit && info.build.commit !== "unknown" ? `${info.build.commit}${info.build.date ? " · " + info.build.date : ""}` : "源码运行" }),
      row({ title: "运行环境", sub: `${info.platform}`, right: `Python ${info.python}` }),
      row({ title: "主机名", right: info.hostname }),
    ),
    group(
      "数据位置",
      row({ title: "数据目录", sub: info.data_dir, right: "本机" }),
      row({ title: "记忆目录", sub: info.memory_dir, right: "本机" }),
    ),
    group(
      "链接",
      row({ icon: "doc", tint: "gray", title: "开源仓库", sub: info.links?.repo ?? "", right: "打开", onClick: () => window.open(info.links.repo, "_blank", "noopener,noreferrer") }),
      row({ icon: "mail", tint: "gray", title: "问题反馈", sub: info.links?.issues ?? "", right: "打开", onClick: () => window.open(info.links.issues, "_blank", "noopener,noreferrer") }),
    ),
    h(
      "div",
      { class: "drawer-footer split" },
      h("button", { class: "btn ghost small", type: "button", text: "更新日志", onclick: () => void openChangelog() }),
      h("button", { class: "btn ghost small", type: "button", text: "复制版本信息", onclick: () => copyText(diagnosticText(info, null)) }),
    ),
  );
}

export async function openChangelog(): Promise<void> {
  const body = h("div", { class: "drawer-stack changelog" }, h("p", { class: "muted small", text: "正在读取更新日志…" }));
  openDrawer("更新日志", body);
  const info = await loadAbout(true);
  body.replaceChildren();
  if (!info) {
    body.append(h("p", { class: "muted small", text: "读不到更新日志：网关可能没在运行。" }));
    return;
  }
  const current = host.getBootstrap()?.version ?? info.version;
  if (!info.changelog.length) {
    body.append(h("p", { class: "muted small", text: "还没有记录更新日志。" }));
    return;
  }
  for (const entry of info.changelog) {
    body.append(
      h(
        "article",
        { class: `log-entry${entry.version === current ? " current" : ""}` },
        h(
          "header",
          { class: "log-head" },
          h("h3", { class: "log-version", text: `v${entry.version}` }),
          entry.version === current ? h("span", { class: "pill accent-pill", text: "当前版本" }) : null,
          h("span", { class: "log-date muted small", text: entry.date }),
        ),
        h("ul", { class: "log-items" }, ...entry.items.map((item) => h("li", { text: item }))),
      ),
    );
  }
}

const LEGAL_TEXT: Record<"privacy" | "terms", { title: string; updated: string; sections: [string, string][] }> = {
  privacy: {
    title: "隐私说明",
    updated: "2027-01-02",
    sections: [
      ["一句话", "Butler 是本地优先的工具：你的数据留在本机，没有遥测，没有统计上报，没有账号服务器。"],
      ["数据存在哪", "记忆、用量账本、待确认记录、定时任务、反馈与会话记录都保存在本机 data/ 目录（记忆单独在 data/butler_memory）。面板只在本机网关上读写这些文件。"],
      ["令牌怎么存", "访问令牌由 butler open 生成，只存在当前标签页的 sessionStorage；关掉标签页或点「退出登录」即清掉。连接设置里的网关地址存在本机 localStorage。"],
      ["界面偏好", "外观主题、减少动态效果、通知开关、引导是否看过、最后看到的版本号存在本机浏览器 localStorage，不上传。"],
      ["模型请求", "对话与定时任务会把提示发给你自己配置的模型服务商（例如 DeepSeek），API Key 只写本机 .env（0600）。请求直达服务商，不经过 Butler 的中转服务器。"],
      ["反馈", "反馈只追加到本机 data/feedback.jsonl，不会自动上传；需要开发者看到时，请自行复制诊断信息到 GitHub Issues。"],
      ["你的控制权", "可以随时备份或删除 data/ 目录；可以在「软件」卡片卸载程序并把文件送进隔离区还原；可以在个人中心退出登录、清除本机令牌。"],
    ],
  },
  terms: {
    title: "用户协议",
    updated: "2027-01-02",
    sections: [
      ["许可", "Butler 以 MIT 许可证开源。你可以在许可证允许的范围内使用、修改和分发。"],
      ["按现状提供", "本软件按「现状」提供，不附带任何明示或默示的担保。请在批准会改动文件、执行命令或产生费用的动作前自己确认风险。"],
      ["你的责任", "你批准的动作才会执行。请自行备份重要文件，并在无人值守的定时任务上设置花费上限与确认策略。"],
      ["本地工具说明", "Butler 是本地单用户客户端，不提供云端账号、付费订阅或广告服务；连接网关的令牌等同于本机访问凭证，请勿分享给不信任的人。"],
      ["第三方服务", "你在 Butler 中配置的模型服务商受其各自的服务条款约束。"],
    ],
  },
};

export function openLegal(kind: "privacy" | "terms"): void {
  const data = LEGAL_TEXT[kind];
  const body = h(
    "div",
    { class: "drawer-stack legal" },
    h("p", { class: "muted small", text: `更新日期：${data.updated}` }),
    ...data.sections.map(([head, text]) =>
      h("section", { class: "legal-section" }, h("h3", { text: head }), h("p", { text })),
    ),
  );
  openDrawer(data.title, body);
}

// ── 首次引导 & 版本更新提示 ─────────────────────────────────────────

function onboardingAction(action: string): void {
  // 用户已经从清单里挑了一件事去做，说明引导看过了：记下来，后面刷新不再重复弹「上手清单」
  setPref("guided", true);
  closeModal();
  if (action === "fill_llm") {
    host.openLlm();
  } else if (action === "open_chat") {
    host.jumpTo("chat");
  } else if (action === "open_activity" || action === "open_schedule") {
    host.jumpTo("activity");
  } else if (action === "show_budget") {
    openModal(
      "设一个花费上限",
      h(
        "div",
        { class: "stack" },
        h("p", { text: "在 config/config.yaml 里加两行，跑飞的循环会自己停：" }),
        h("pre", { class: "detail", text: "agent:\n  max_cost: 5      # 单任务最多 5 元\n  max_tokens: 200000" }),
        h("p", { class: "muted small", text: "超了会把状态记成 budget_exceeded，不会静默继续花钱。" }),
      ),
    );
  }
}

const ONBOARD_ACTION_LABEL: Record<string, string> = {
  fill_llm: "填 key",
  open_chat: "去说一句",
  open_activity: "看活动",
  open_schedule: "建一个",
  show_budget: "看怎么设",
};

export function maybeShowOnboarding(): void {
  const bootstrap = host.getBootstrap();
  const onboarding = bootstrap?.onboarding;
  const prefs = getPrefs();
  if (!onboarding || onboarding.complete || prefs.guided) return;
  const items = onboarding.items ?? [];
  const total = onboarding.total || items.length;
  const done = onboarding.done ?? items.filter((item) => item.done).length;

  const dismiss = (): void => {
    setPref("guided", true);
    closeModal();
  };

  const body = h(
    "div",
    { class: "onboard" },
    h(
      "div",
      { class: "onboard-hero" },
      h("span", { class: "brand-orb", "aria-hidden": "true" }),
      h("h2", { class: "onboard-title", text: "欢迎使用 Butler" }),
      h("p", { class: "onboard-sub muted", text: "助手已经在这台电脑上了。完成下面几件事，就能让它开始替你干活：" }),
    ),
    h(
      "div",
      { class: "onboard-progress", "aria-label": `已完成 ${done}/${total}` },
      h("div", { class: "onboard-bar" }, h("span", { class: "onboard-bar-fill", "data-done": String(done), "data-total": String(total) })),
      h("span", { class: "muted small onboard-frac", text: `${done} / ${total} 已完成` }),
    ),
    h(
      "ul",
      { class: "onboard-list" },
      ...items.map((item) =>
        h(
          "li",
          { class: `onboard-item${item.done ? " done" : ""}` },
          h("span", { class: "onboard-check", "aria-hidden": "true", text: item.done ? "✓" : "" }),
          h(
            "span",
            { class: "onboard-text" },
            h("span", { class: "onboard-item-title", text: item.title }),
            h("span", { class: "muted small", text: item.detail }),
          ),
          item.done
            ? h("span", { class: "pill quiet", text: "已完成" })
            : h(
                "button",
                { class: "btn small", type: "button", text: ONBOARD_ACTION_LABEL[item.action] ?? "去做", onclick: () => onboardingAction(item.action) },
              ),
        ),
      ),
    ),
    h(
      "div",
      { class: "onboard-actions" },
      h("button", { class: "btn ghost", type: "button", text: "先逛逛，稍后再说", onclick: dismiss }),
      h("button", { class: "btn primary", type: "button", text: "开始使用", onclick: dismiss }),
    ),
  );
  openModal("上手清单", body);
  // 进度条宽度不能用内联 style（CSP 禁止），用类名控制到 5 档
  const fill = body.querySelector<HTMLElement>(".onboard-bar-fill");
  if (fill) fill.className = `onboard-bar-fill step-${Math.max(0, Math.min(5, Math.round((done / Math.max(1, total)) * 5)))}`;
}

export async function maybeShowUpdate(): Promise<void> {
  const info = await loadAbout();
  if (!info) return;
  const prefs = getPrefs();
  const seen = prefs.seenVersion;
  if (!seen) {
    setPref("seenVersion", info.version);
    return;
  }
  if (seen === info.version) return;
  const entry = info.changelog.find((item) => item.version === info.version) ?? info.changelog[0];
  const body = h(
    "div",
    { class: "update-note" },
    h(
      "div",
      { class: "update-head" },
      h("span", { class: "brand-orb small", "aria-hidden": "true" }),
      h("div", {}, h("h3", { text: `Butler v${info.version}` }), h("p", { class: "muted small", text: entry?.date ? `发布于 ${entry.date}` : "新版本已就绪" })),
    ),
    entry
      ? h("ul", { class: "log-items" }, ...entry.items.map((item) => h("li", { text: item })))
      : h("p", { class: "muted", text: "这次更新没有写更新日志。" }),
    h(
      "div",
      { class: "card-actions" },
      h("button", { class: "btn", type: "button", text: "查看全部更新日志", onclick: () => { setPref("seenVersion", info.version); void openChangelog(); } }),
      h("button", { class: "btn primary", type: "button", text: "知道了", onclick: () => { setPref("seenVersion", info.version); closeModal(); } }),
    ),
  );
  openModal("有新版本可用", body);
}

// ── 骨架屏 / 连接页 / 404 ───────────────────────────────────────────

export function buildSkeleton(): HTMLElement {
  const layout: [string, number][] = [
    ["zone-today", 3],
    ["zone-chat", 3],
    ["zone-music", 3],
    ["zone-activity", 3],
    ["zone-memory", 2],
    ["zone-billing", 2],
    ["zone-software", 4],
  ];
  const grid = h("div", { class: "bento skeleton-bento", "aria-busy": "true", "aria-label": "正在加载 Butler" });
  for (const [cls, lines] of layout) {
    const card = h(
      "section",
      { class: `zone skeleton-card ${cls}` },
      h(
        "div",
        { class: "skel-head" },
        h("span", { class: "skel-block skel-icon" }),
        h("span", { class: "skel-col" }, h("span", { class: "skel-line skel-w40" }), h("span", { class: "skel-line skel-w28 skel-dim" })),
      ),
      ...Array.from({ length: lines }, () => h("span", { class: "skel-block skel-row" })),
    );
    grid.append(card);
  }
  return grid;
}

export interface ConnectPageOpts {
  error: ApiError | Error;
  onConnect: () => Promise<void> | void;
}

function isApiError(error: ApiError | Error): error is ApiError {
  return Boolean((error as ApiError).code);
}

/** 登录 / 连接页（账号入口）：本地单用户工具，令牌就是账号。 */
export function buildConnectPage(opts: ConnectPageOpts): HTMLElement {
  const error = opts.error;
  const code = isApiError(error) ? error.code : "error";
  const isNetwork = code === "network";
  const isNoToken = code === "no_token";
  const isAuth = code === "unauthorized";
  const isLoggedOut = code === "logged_out";

  let title = "连上你的 Butler";
  let lead = "在本机网关上打开面板。令牌由终端里的 butler open 生成，不经过任何账号服务器。";
  let alertText = "";
  if (isNetwork) {
    title = "连不上 Butler";
    lead = "网关没有响应。确认 Butler 正在这台电脑上运行，再试一次。";
    alertText = "连不上网关 · 确认 Butler 正在运行，且地址填对了。";
  } else if (isAuth) {
    // 标题和导语已经把原因说清了，不再红条重复一遍
    title = "令牌不对或已失效";
    lead = "用 butler open 重新打开一次，或在下面粘贴新的访问令牌。";
  } else if (isNoToken) {
    title = "网关还没配访问令牌";
    lead = "先在终端设置访问令牌，再回来连接。";
    alertText = "在终端跑 butler config 设置 rest_api_bearer_token，然后回来重试。";
  } else if (isLoggedOut) {
    title = "已退出登录";
    lead = "这个标签页里的令牌已经清掉。重新用 butler open 打开，或在下面填令牌。";
  } else if (error?.message) {
    alertText = error.message;
  }

  const tokenInput = h("input", {
    class: "input auth-input",
    type: "password",
    placeholder: "粘贴访问令牌（Bearer token）",
    autocomplete: "off",
    spellcheck: "false",
  }) as HTMLInputElement;
  tokenInput.value = getToken();
  const baseInput = h("input", {
    class: "input auth-input",
    type: "text",
    placeholder: "网关地址（同源留空）",
    autocomplete: "off",
    spellcheck: "false",
  }) as HTMLInputElement;
  baseInput.value = getBase();
  const connectBtn = h("button", { class: "btn primary auth-submit", type: "button", text: "连接" }) as HTMLButtonElement;

  const tryConnect = async (): Promise<void> => {
    connectBtn.disabled = true;
    connectBtn.textContent = "正在连接…";
    setToken(tokenInput.value);
    setBase(baseInput.value);
    try {
      await opts.onConnect();
    } finally {
      connectBtn.disabled = false;
      connectBtn.textContent = "连接";
    }
  };
  connectBtn.addEventListener("click", () => void tryConnect());
  tokenInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void tryConnect();
  });

  const card = h(
    "div",
    { class: "auth-card" },
    h(
      "div",
      { class: "auth-brand" },
      h("span", { class: "brand-orb", "aria-hidden": "true" }),
      h("div", {}, h("h1", { class: "auth-title", text: title }), h("p", { class: "auth-lead muted", text: lead })),
    ),
    alertText
      ? h(
          "div",
          { class: `auth-alert ${isNetwork ? "warn" : "bad"}`, role: "alert" },
          icon(isNetwork ? "offline" : "info"),
          h("span", { text: alertText }),
        )
      : null,
    h(
      "div",
      { class: "auth-form" },
      h("label", { class: "field" }, h("span", { class: "field-label", text: "访问令牌" }), tokenInput),
      h("label", { class: "field" }, h("span", { class: "field-label", text: "网关地址（可选）" }), baseInput),
      connectBtn,
    ),
    h(
      "div",
      { class: "auth-hint" },
      h("div", { class: "auth-hint-head" }, h("span", { class: "auth-hint-title", text: "在终端运行这一行" }), h("span", { class: "pill quiet", text: "推荐" })),
      h("div", { class: "auth-cmd-row" }, h("code", { class: "auth-cmd", text: "butler open" }), h("button", { class: "btn ghost small", type: "button", text: "复制", onclick: () => copyText("butler open") })),
      h("p", { class: "muted small", text: "它会打开浏览器并自动带上令牌，不用手抄。换电脑或换浏览器，再执行一次就好。" }),
    ),
    h(
      "p",
      { class: "auth-note muted small", text: "Butler 是本地单用户工具，没有云端账号：无需注册、找回密码或第三方登录。令牌等同于本机访问凭证，只保存在当前标签页。" },
    ),
    h(
      "div",
      { class: "auth-foot" },
      h("button", { class: "link-btn", type: "button", text: "隐私说明", onclick: () => openLegal("privacy") }),
      h("span", { class: "muted", text: "·" }),
      h("button", { class: "link-btn", type: "button", text: "用户协议", onclick: () => openLegal("terms") }),
      h("span", { class: "muted", text: "·" }),
      h("button", { class: "link-btn", type: "button", text: "帮助中心", onclick: () => openHelp() }),
    ),
  );

  // 网络异常时主按钮「连接」本身就是重试入口，不再叠一个多余的次按钮
  const shellEl = h("div", { class: "auth-shell" }, card);
  return shellEl;
}

export function build404Page(onGo: (zone: string) => void): HTMLElement {
  const zones = host.zones();
  return h(
    "div",
    { class: "state-page" },
    h("div", { class: "state-code", text: "404" }),
    h("h2", { class: "state-title", text: "这个页面不存在" }),
    h("p", { class: "state-text muted", text: "链接可能过期了，或者分区名写错了。下面这些分区都在：" }),
    h(
      "div",
      { class: "state-zones" },
      ...zones.map((zone) => h("button", { class: "chip", type: "button", text: zone.title, onclick: () => onGo(zone.id) })),
    ),
    h("button", { class: "btn primary", type: "button", text: "回到今日", onclick: () => onGo("today") }),
  );
}

// ── 头像菜单 & 顶栏接线 ─────────────────────────────────────────────

let menuNode: HTMLElement | null = null;

function closeMenu(): void {
  menuNode?.remove();
  menuNode = null;
}

function toggleMenu(): void {
  if (menuNode) {
    closeMenu();
    return;
  }
  const item = (iconName: keyof typeof ICON, label: string, sub: string | undefined, action: () => void, danger = false): HTMLElement =>
    h(
      "button",
      {
        class: `menu-item${danger ? " danger" : ""}`,
        type: "button",
        role: "menuitem",
        onclick: () => {
          closeMenu();
          action();
        },
      },
      h("span", { class: "menu-item-icon", "aria-hidden": "true", html: ICON[iconName] }),
      h("span", { class: "menu-item-text" }, h("span", { text: label }), sub ? h("span", { class: "menu-item-sub", text: sub }) : null),
    );

  menuNode = h(
    "div",
    { class: "user-menu", role: "menu", "aria-label": "账号菜单" },
    h(
      "div",
      { class: "user-menu-head" },
      h("span", { class: "avatar", "aria-hidden": "true", text: "B" }),
      h("div", {}, h("strong", { text: host.getBootstrap()?.version ? `Butler v${host.getBootstrap()?.version}` : "Butler" }), h("p", { class: "muted small", text: "本机管理员 · 本地模式" })),
    ),
    item("spark", "个人中心", "资料、偏好、设备与会话", () => openProfile()),
    item("bell", "通知中心", "待确认与失败任务", () => openNotifications()),
    item("key", "连接与令牌", "更换令牌或网关地址", () => host.openConnect()),
    h("div", { class: "menu-sep" }),
    item("help", "帮助中心", undefined, () => openHelp()),
    item("mail", "反馈与建议", undefined, () => openFeedback()),
    item("info", "关于 Butler", undefined, () => void openAbout()),
    item("history", "更新日志", undefined, () => void openChangelog()),
    h("div", { class: "menu-sep" }),
    item("logout", "退出登录 / 切换令牌", undefined, async () => {
      const ok = await confirmDialog({
        title: "退出登录？",
        message: "会清掉这个标签页里保存的访问令牌，下次需要重新用 butler open 打开，或手动填令牌。",
        confirmText: "退出登录",
        danger: true,
      });
      if (ok) host.logout();
    }, true),
  );
  const anchor = document.querySelector<HTMLElement>(".topbar-actions");
  anchor?.append(menuNode);
  window.setTimeout(() => {
    const onDocClick = (event: MouseEvent): void => {
      const target = event.target as Node;
      if (menuNode && !menuNode.contains(target) && !(document.getElementById("btn-avatar")?.contains(target))) {
        closeMenu();
        document.removeEventListener("click", onDocClick, true);
      }
    };
    document.addEventListener("click", onDocClick, true);
  }, 0);
}

/** 顶栏与全局快捷键接线；每个页面只调用一次。 */
export function initShell(shellHost: ShellHost): void {
  host = shellHost;
  applyPrefs();

  document.getElementById("btn-search")?.addEventListener("click", () => openSearch());
  document.getElementById("btn-bell")?.addEventListener("click", () => openNotifications());
  document.getElementById("btn-avatar")?.addEventListener("click", (event) => {
    event.stopPropagation();
    toggleMenu();
  });

  window.addEventListener("keydown", (event) => {
    const mod = event.metaKey || event.ctrlKey;
    if (mod && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (document.querySelector("dialog[open]")) {
        // 已在某个弹层里：直接聚焦搜索框更好，这里只处理搜索面板
        const existing = document.querySelector<HTMLInputElement>(".search-input");
        if (existing) existing.focus();
        return;
      }
      openSearch();
      return;
    }
    const target = event.target as HTMLElement | null;
    const typing = Boolean(target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable));
    if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey && !document.querySelector("dialog[open]")) {
      event.preventDefault();
      openSearch();
    }
  });

  // 网关断开 / 恢复：由 api.ts 派发
  const bar = document.getElementById("offline-bar");
  const showBar = (text: string | null): void => {
    if (!bar) return;
    if (text === null) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const label = bar.querySelector<HTMLElement>(".offline-text");
    if (label) label.textContent = text;
  };
  window.addEventListener("butler:network-error", () => showBar("连不上网关 · 检查 Butler 是否在运行"));
  window.addEventListener("butler:network-ok", () => showBar(null));
  document.getElementById("offline-retry")?.addEventListener("click", () => {
    host.refresh();
    void refreshNotifications();
  });
  window.addEventListener("offline", () => showBar("网络已断开 · 已加载的内容仍可查看"));
  window.addEventListener("online", () => {
    showBar(null);
    void refreshNotifications();
  });
}

export function afterBoot(bootstrap: Bootstrap): void {
  void refreshNotifications();
  window.setInterval(() => void refreshNotifications(), 60_000);
  window.addEventListener("focus", () => void refreshNotifications());
  window.setTimeout(() => {
    maybeShowOnboarding();
    void maybeShowUpdate();
  }, 420);
  void bootstrap;
}

