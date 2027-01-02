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
import { autoFocusInput, renderChat } from "./chat";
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

/** 每张卡一个线性图标（SF Symbols 口径：细线、圆头、单色），配独立 tint 让小色块带来层次 */
const ZONE_ICONS: Record<string, string> = {
  today:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M4.5 12H2.3M21.7 12h-2.2M5.6 5.6 7.2 7.2M16.8 16.8l1.6 1.6M18.4 5.6l-1.6 1.6M7.2 16.8l-1.6 1.6"/></svg>',
  chat:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7.5A3.5 3.5 0 0 1 7.5 4h9A3.5 3.5 0 0 1 20 7.5v6A3.5 3.5 0 0 1 16.5 17H11l-4.5 3.2V17h-.5A3.5 3.5 0 0 1 4 13.5z"/><path d="M8.5 9h7M8.5 12h4.5"/></svg>',
  music:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V6.5l10-2v11"/><circle cx="6.8" cy="18" r="2.3"/><circle cx="16.8" cy="15.5" r="2.3"/></svg>',
  activity:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12h4l2.5-6.5 4.5 13L16.5 12H21"/></svg>',
  memory:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4.5h12a1.5 1.5 0 0 1 1.5 1.5v12A1.5 1.5 0 0 1 18 19.5H6A1.5 1.5 0 0 1 4.5 18V6A1.5 1.5 0 0 1 6 4.5z"/><path d="M8.5 9h7M8.5 12h7M8.5 15h4"/></svg>',
  billing:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5.5" width="18" height="13" rx="3"/><path d="M3 10h18M7 15h3"/></svg>',
  software:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="6.5" height="6.5" rx="2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="2"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="2"/></svg>',
};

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
    window.setTimeout(() => autoFocusInput(input), 260);
  }
}

export async function renderUnified(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;
  const disposers: Array<() => void> = [];

  const grid = h("div", { class: "bento", role: "region", "aria-label": "Butler 总览" });

  const mountZone = async (spec: ZoneSpec): Promise<void> => {
    const sub = h("p", { class: "zone-sub muted", id: `zone-sub-${spec.id}` });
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
        h("span", { class: "zone-icon", "aria-hidden": "true", html: ZONE_ICONS[spec.id] ?? "" }),
        h(
          "div",
          { class: "zone-heading" },
          h("h2", { class: "zone-title", id: `zone-title-${spec.id}`, text: spec.title }),
          sub,
        ),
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

    const skeleton = (): HTMLElement =>
      h(
        "div",
        { class: "zone-skeleton", "aria-hidden": "true" },
        h("span", { class: "skel-line skel-w32 skel-dim" }),
        h("span", { class: "skel-block skel-row" }),
        h("span", { class: "skel-block skel-row" }),
        h("span", { class: "skel-line skel-w60 skel-dim" }),
      );

    const run = async (): Promise<void> => {
      // 数据到达前先给卡片一个同形状的骨架，避免整卡空白或高度跳变
      body.replaceChildren(skeleton());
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
