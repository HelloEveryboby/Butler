/**
 * 单屏总览：把原来的 7 个屏幕（今日 / 对话 / 活动 / 记忆 / 账单 / 软件 / 音乐）
 * 整合到一个 Apple HIG 风格的面板里——每屏是一张卡片，全部同时在线。
 *
 * 设计口径（apple-design-skill / HIG）：
 * - Clarity：一张卡片只回答一个问题，标题 + 副标题把「现在是什么状态」说清楚；
 * - Deference：卡片是中性材质（systemGroupedBackground 上抬一层 secondary），
 *   只有可操作项与焦点用 systemBlue；
 * - Depth：大圆角（22px）+ 1px 分隔线 + 轻阴影，层次靠材质而不是高饱和色块；
 * - Adaptivity：宽屏 12 栏 bento 排布；窄屏单列纵向滚动，顶部分段芯片可跳转。
 *
 * 每个原屏幕都按原样 `renderXxx(host, ctx)` 挂载，只是给它们换了一个作用域化 ctx：
 * - setSub 写到卡片自己的副标题，而不是全局顶栏；
 * - navigate 在总览内变成「滚动到目标卡片并聚焦」（对话卡聚焦输入框）；
 * - bootstrap / reloadBootstrap 仍然借用外层 ctx，刷新后所有卡片看到同一份状态。
 */

import type { AppContext } from "./today";
import { renderToday } from "./today";
import { renderChat } from "./chat";
import { renderActivity } from "./activity";
import { renderMemory } from "./memory";
import { renderBilling } from "./billing";
import { renderSoftware } from "./software";
import { renderMusicCard } from "./music";
import { h } from "../ui";

export interface ZoneSpec {
  id: string;
  title: string;
  /** 网格跨度：桌面 12 栏；平板 6 栏；手机 1 栏（样式见 styles.css 的 .zone-*） */
  className: string;
  render: (root: HTMLElement, ctx: AppContext) => Promise<() => void>;
}

export const ZONES: ZoneSpec[] = [
  { id: "today", title: "今日", className: "zone-today", render: renderToday },
  { id: "chat", title: "对话", className: "zone-chat", render: renderChat },
  { id: "music", title: "音乐", className: "zone-music", render: renderMusicCard },
  { id: "activity", title: "活动", className: "zone-activity", render: renderActivity },
  { id: "memory", title: "记忆", className: "zone-memory", render: renderMemory },
  { id: "billing", title: "账单", className: "zone-billing", render: renderBilling },
  { id: "software", title: "软件", className: "zone-software", render: renderSoftware },
];

const ZONE_TITLE: Record<string, string> = Object.fromEntries(ZONES.map((zone) => [zone.id, zone.title]));

/** 总览内跳转：不换屏，滚到对应卡片；对话卡把光标直接放进输入框 */
function focusZone(id: string): void {
  const zone = document.getElementById(`zone-${ZONES.some((item) => item.id === id) ? id : "today"}`);
  if (!zone) return;
  zone.scrollIntoView({ behavior: "smooth", block: "start" });
  zone.classList.remove("zone-flash");
  // 强制一次重排让动画可以重放
  void zone.offsetWidth;
  zone.classList.add("zone-flash");
  window.setTimeout(() => zone.classList.remove("zone-flash"), 1200);
  if (id === "chat") {
    const input = document.querySelector<HTMLTextAreaElement>("#zone-chat #chat-input");
    window.setTimeout(() => input?.focus({ preventScroll: true }), 260);
  }
}

export async function renderUnified(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;
  const disposers: Array<() => void> = [];

  const grid = h("div", { class: "bento", role: "region", "aria-label": "Butler 总览" });

  const mountZone = async (spec: ZoneSpec): Promise<void> => {
    const sub = h("p", { class: "zone-sub muted", id: `zone-sub-${spec.id}` });
    const jump = h(
      "button",
      {
        class: "zone-jump",
        type: "button",
        title: `定位到 ${spec.title}`,
        "aria-label": `定位到 ${spec.title}`,
        onclick: () => focusZone(spec.id),
      },
      "◎",
    );
    const body = h("div", { class: "zone-body" });
    const card = h(
      "section",
      {
        class: `zone ${spec.className}`,
        id: `zone-${spec.id}`,
        "data-zone": spec.id,
        "aria-labelledby": `zone-title-${spec.id}`,
      },
      h(
        "header",
        { class: "zone-head" },
        h(
          "div",
          { class: "zone-heading" },
          h("span", { class: "zone-dot", "aria-hidden": "true" }),
          h("h2", { class: "zone-title", id: `zone-title-${spec.id}`, text: spec.title }),
          sub,
        ),
        jump,
      ),
      body,
    );
    grid.append(card);

    const scoped: AppContext = {
      get bootstrap() {
        return ctx.bootstrap;
      },
      navigate: (target: string) => {
        if (target === spec.id) {
          // 在今日卡里点「去对话」之类：目标是别的卡；指向自己就只把它滚出来
          focusZone(spec.id);
          return;
        }
        focusZone(target);
      },
      setSub: (text: string) => {
        sub.textContent = text;
      },
      reloadBootstrap: async () => {
        await ctx.reloadBootstrap();
      },
    };

    const run = async (): Promise<void> => {
      try {
        const dispose = await spec.render(body, scoped);
        if (disposed) {
          dispose?.();
          return;
        }
        disposers.push(dispose);
      } catch (error) {
        if (disposed) return;
        body.replaceChildren(
          h(
            "div",
            { class: "zone-error" },
            h("strong", { text: `${spec.title}暂时读不到` }),
            h("p", { class: "muted small", text: (error as Error).message }),
            h(
              "button",
              {
                class: "btn small",
                type: "button",
                onclick: () => {
                  body.replaceChildren();
                  void run();
                },
              },
              "重试",
            ),
          ),
        );
      }
    };
    await run();
  };

  root.replaceChildren(grid);
  // 7 张卡各自拉数据、各自失败重试，一张卡慢不挡其它卡
  await Promise.all(ZONES.map((spec) => mountZone(spec)));
  if (disposed) {
    for (const dispose of disposers) dispose?.();
    return () => {};
  }

  return () => {
    disposed = true;
    for (const dispose of disposers) {
      try {
        dispose?.();
      } catch {
        /* 单张卡清理失败不挡其它卡 */
      }
    }
    disposers.length = 0;
  };
}

/** 顶部分段芯片的锚点列表（main.ts 用） */
export function zoneChips(): { id: string; title: string }[] {
  return ZONES.map((zone) => ({ id: zone.id, title: ZONE_TITLE[zone.id] }));
}
