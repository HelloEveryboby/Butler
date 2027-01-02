/** 极简 DOM 工具：不引框架，但保留类型检查。 */

type Child = Node | string | number | null | undefined | false;

export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, unknown> = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = String(value);
    else if (key === "text") node.textContent = String(value);
    else if (key === "html") node.innerHTML = String(value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value as EventListener);
    } else if (key === "dataset" && typeof value === "object") {
      Object.assign(node.dataset, value as Record<string, string>);
    } else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, String(value));
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "number" ? String(child) : child);
  }
  return node;
}

export function clear(node: HTMLElement): void {
  while (node.firstChild) node.removeChild(node.firstChild);
}

export function money(list: { currency: string; total: number }[] | undefined): string {
  if (!list || list.length === 0) return "—";
  const symbol: Record<string, string> = { CNY: "¥", USD: "$", EUR: "€" };
  return list
    .map((item) => `${symbol[item.currency] ?? item.currency + " "}${formatAmount(item.total)}`)
    .join(" + ");
}

export function formatAmount(value: number): string {
  if (!Number.isFinite(value)) return "—";
  if (value === 0) return "0";
  if (value < 0.01) return value.toFixed(4);
  if (value < 1) return value.toFixed(3);
  if (value < 100) return value.toFixed(2);
  return value.toFixed(1);
}

export function tokens(value: number | undefined): string {
  const n = value ?? 0;
  if (n < 1000) return `${n}`;
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`;
  return `${(n / 1_000_000).toFixed(2)}M`;
}

export function when(ts: number | null | undefined): string {
  if (!ts) return "";
  const delta = Date.now() / 1000 - ts;
  if (delta < 60) return "刚刚";
  if (delta < 3600) return `${Math.floor(delta / 60)} 分钟前`;
  if (delta < 86400) return `${Math.floor(delta / 3600)} 小时前`;
  const date = new Date(ts * 1000);
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日`;
}

export function clock(ts: number | null | undefined): string {
  if (!ts) return "";
  const date = new Date(ts * 1000);
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

const STATUS_LABEL: Record<string, string> = {
  done: "做完了",
  completed: "做完了",
  running: "正在做",
  waiting_confirm: "等你确认",
  needs_confirmation: "等你确认",
  pending: "等你确认",
  failed: "没做成",
  timeout: "超时",
  deferred: "暂停",
  stopped: "我停下了",
  approved: "已允许",
  denied: "未允许",
  expired: "已过期",
};

export function statusLabel(status: string | null | undefined): string {
  const key = (status ?? "").toLowerCase();
  return STATUS_LABEL[key] ?? status ?? "未知";
}

export function statusTone(status: string | null | undefined): string {
  const key = (status ?? "").toLowerCase();
  if (["done", "completed", "approved"].includes(key)) return "ok";
  if (["failed", "timeout", "denied"].includes(key)) return "bad";
  if (["waiting_confirm", "needs_confirmation", "pending"].includes(key)) return "warn";
  if (["running"].includes(key)) return "live";
  return "idle";
}

export function badge(status: string | null | undefined): HTMLElement {
  return h("span", { class: `badge ${statusTone(status)}`, text: statusLabel(status) });
}

let toastTimer = 0;
export function toast(message: string, tone: "ok" | "bad" = "ok"): void {
  const node = document.getElementById("toast");
  if (!node) return;
  node.textContent = message;
  node.className = `toast show ${tone}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    node.className = "toast";
  }, 3200);
}

export function openModal(title: string, body: HTMLElement): void {
  const dialog = document.getElementById("modal") as HTMLDialogElement | null;
  const titleNode = document.getElementById("modal-title");
  const bodyNode = document.getElementById("modal-body");
  if (!dialog || !titleNode || !bodyNode) return;
  titleNode.textContent = title;
  bodyNode.replaceChildren(body);
  if (!dialog.open) {
    dialog.setAttribute("tabindex", "-1");
    dialog.showModal();
    // 焦点落在弹层本身，而不是右上角的关闭钮（否则一打开就亮一圈焦点环）
    dialog.focus();
  }
}

export function closeModal(): void {
  const dialog = document.getElementById("modal") as HTMLDialogElement | null;
  if (dialog?.open) dialog.close();
}

export function empty(title: string, hint: string, actions: HTMLElement[] = []): HTMLElement {
  return h(
    "div",
    { class: "empty" },
    h("p", { class: "empty-title", text: title }),
    h("p", { class: "muted", text: hint }),
    actions.length ? h("div", { class: "empty-actions" }, ...actions) : null,
  );
}

export function section(title: string, ...children: Child[]): HTMLElement {
  return h("section", { class: "section" }, h("h2", { class: "section-title", text: title }), ...children);
}
