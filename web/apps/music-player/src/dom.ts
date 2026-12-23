/** DOM 小工具：取节点、造节点、提示条、底部弹层。 */

export function $<T extends HTMLElement = HTMLElement>(id: string): T {
  const node = document.getElementById(id);
  if (!node) throw new Error(`页面缺少节点 #${id}`);
  return node as T;
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string | null,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

let toastTimer = 0;

/** 一次性提示：给操作一个有去无回的确认感，不打断播放 */
export function toast(message: string): void {
  const node = $("toast");
  node.textContent = message;
  node.hidden = false;
  requestAnimationFrame(() => node.classList.add("show"));
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    node.classList.remove("show");
    window.setTimeout(() => {
      node.hidden = true;
    }, 220);
  }, 2200);
}

export interface Sheet {
  layer: HTMLDivElement;
  card: HTMLDivElement;
  close(): void;
}

/** 轻量弹层：点遮罩关闭，不做动画队列（同时只会有一个） */
export function sheet(): Sheet {
  const layer = el("div", "sheet");
  const card = el("div", "sheet-card");
  layer.append(card);
  const close = () => layer.remove();
  layer.addEventListener("click", (event) => {
    if (event.target === layer) close();
  });
  document.body.append(layer);
  return { layer, card, close };
}
