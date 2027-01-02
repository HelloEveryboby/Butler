/**
 * 分区页面：7 个分区（今日 / 对话 / 音乐 / 活动 / 记忆 / 账单 / 软件）各是一页，
 * 由左侧导航 + hash 路由（#/chat、#/today …）切换，一次只挂载当前页。
 *
 * 设计口径（v3「终端工作台」，参照 Claude Code / Codex 的主界面）：
 * - 左侧一条窄的纯文本导航，主区域一页只做一件事；
 * - 默认进「对话」：上面是消息/步骤流，底部是输入框（像 agent CLI 的主界面）；
 * - 不再用卡片网格同时堆 7 屏——其它分区从侧栏切过去，浏览器前进/后退可用。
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
  className: string;
  render: (root: HTMLElement, ctx: AppContext) => Promise<() => void>;
}

export const ZONES: ZoneSpec[] = [
  { id: "today", title: "今日", className: "zone-today", render: renderToday },
  { id: "chat", title: "对话", className: "zone-chat", render: renderChat },
  { id: "activity", title: "活动", className: "zone-activity", render: renderActivity },
  { id: "memory", title: "记忆", className: "zone-memory", render: renderMemory },
  { id: "billing", title: "账单", className: "zone-billing", render: renderBilling },
  { id: "software", title: "软件", className: "zone-software", render: renderSoftware },
  { id: "music", title: "音乐", className: "zone-music", render: renderMusicCard },
];

const ZONE_TITLE: Record<string, string> = Object.fromEntries(ZONES.map((zone) => [zone.id, zone.title]));

/** 侧栏导航用的线性小图标（16px，单色，跟随文字颜色） */
export const ZONE_ICONS: Record<string, string> = {
  chat:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7.5A3.5 3.5 0 0 1 7.5 4h9A3.5 3.5 0 0 1 20 7.5v6A3.5 3.5 0 0 1 16.5 17H11l-4.5 3.2V17h-.5A3.5 3.5 0 0 1 4 13.5z"/></svg>',
  today:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><path d="M12 7.5V12l3 1.8"/></svg>',
  activity:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12h4l2.5-6.5 4.5 13L16.5 12H21"/></svg>',
  memory:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4.5h12A1.5 1.5 0 0 1 19.5 6v12a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 18V6A1.5 1.5 0 0 1 6 4.5z"/><path d="M8.5 9h7M8.5 12h7M8.5 15h4"/></svg>',
  billing:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 15h3"/></svg>',
  software:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="6.5" height="6.5" rx="1.6"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.6"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.6"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.6"/></svg>',
  music:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V6.5l10-2v11"/><circle cx="6.8" cy="18" r="2.3"/><circle cx="16.8" cy="15.5" r="2.3"/></svg>',
};

/** 页面默认副标题；各屏渲染时会用 ctx.setSub 覆盖成真实状态 */
export const ZONE_SUBS: Record<string, string> = {
  today: "等你确认、正在进行、今天的结果",
  chat: "说一件事；要改文件、执行命令、花钱时会先停下来问你",
  activity: "最近 7 天的活动记录与定时任务",
  memory: "它记住的偏好与结论",
  billing: "token 用量与花费",
  software: "已安装的软件与隔离区",
  music: "本地曲库播放器",
};

export function zoneTitle(id: string): string {
  return ZONE_TITLE[id] ?? id;
}

function zoneSkeleton(): HTMLElement {
  return h(
    "div",
    { class: "zone-skeleton", "aria-hidden": "true" },
    h("span", { class: "skel-line skel-w32 skel-dim" }),
    h("span", { class: "skel-block skel-row" }),
    h("span", { class: "skel-block skel-row" }),
    h("span", { class: "skel-line skel-w60 skel-dim" }),
  );
}

/** 渲染单个分区页；返回清理函数。未知 id 抛错（由调用方走 404）。 */
export async function renderZone(root: HTMLElement, ctx: AppContext, id: string): Promise<() => void> {
  const spec = ZONES.find((zone) => zone.id === id);
  if (!spec) throw new Error(`未知分区：${id}`);
  let disposed = false;

  const body = h("div", { class: "zone-body" });
  const zone = h(
    "section",
    { class: `zone ${spec.className}`, id: `zone-${spec.id}`, "data-zone": spec.id, "aria-label": spec.title },
    body,
  );
  const inner = h("div", { class: "page-inner" }, zone);
  const page = h("div", { class: `page page-${spec.id}` }, inner);
  root.replaceChildren(page);

  const scoped: AppContext = {
    get bootstrap() {
      return ctx.bootstrap;
    },
    navigate: (target: string) => {
      ctx.navigate(target);
    },
    setSub: (text: string) => {
      ctx.setSub(text);
    },
    reloadBootstrap: async () => {
      await ctx.reloadBootstrap();
    },
  };

  const run = async (): Promise<void> => {
    body.replaceChildren(zoneSkeleton());
    try {
      const dispose = await spec.render(body, scoped);
      if (disposed) {
        dispose?.();
        return;
      }
      // renderXxx 返回的清理函数没有地方存时（单页模式）由调用方统一释放
      rootCleanup = dispose;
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

  let rootCleanup: (() => void) | null = null;
  await run();
  return () => {
    disposed = true;
    try {
      rootCleanup?.();
    } catch {
      /* 清理失败不挡路由 */
    }
    rootCleanup = null;
  };
}

/** 侧栏与 404 页用的分区列表（main.ts / shell.ts 用） */
export function zoneChips(): { id: string; title: string }[] {
  return ZONES.map((zone) => ({ id: zone.id, title: ZONE_TITLE[zone.id] }));
}
