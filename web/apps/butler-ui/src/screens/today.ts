import { call, type ActivityItem, type ChecklistItem, type TodayData } from "../api";
import { badge, clock, closeModal, empty, h, money, openModal, section, toast, tokens, when } from "../ui";
import { openLlmSettings } from "./settings";

export interface AppContext {
  bootstrap: import("../api").Bootstrap;
  navigate(id: string): void;
  setSub(text: string): void;
  reloadBootstrap(): Promise<void>;
}

const DRAFT_KEY = "butler.ui.draft";

export function seedDraft(text: string): void {
  try {
    sessionStorage.setItem(DRAFT_KEY, text);
  } catch {
    /* 隐私模式下不可用就退化成手动输入 */
  }
}

export function takeDraft(): string {
  try {
    const value = sessionStorage.getItem(DRAFT_KEY) ?? "";
    sessionStorage.removeItem(DRAFT_KEY);
    return value;
  } catch {
    return "";
  }
}

export async function renderToday(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;

  const paint = async (): Promise<void> => {
    let data: TodayData;
    try {
      data = await call<TodayData>("today");
    } catch (error) {
      root.replaceChildren(
        empty("读不到今天的情况", (error as Error).message, [
          h("button", { class: "btn", type: "button", onclick: () => void paint() }, "重试"),
        ]),
      );
      return;
    }
    if (disposed) return;

    const waitingCount = data.counts.waiting;
    ctx.setSub(
      waitingCount > 0
        ? `有 ${waitingCount} 件等你点头`
        : data.counts.done > 0 || (data.counts.failed ?? 0) > 0
          ? `今天办了 ${data.counts.done} 件${
              (data.counts.failed ?? 0) > 0 ? `，${data.counts.failed} 件没成` : ""
            }`
          : "今天还没有要你操心的事",
    );

    const blocks: HTMLElement[] = [];

    const onboarding = ctx.bootstrap.onboarding;
    if (onboarding && !onboarding.complete) {
      blocks.push(
        setupCard(onboarding.items, onboarding.done, onboarding.total, ctx, paint),
      );
    } else if (ctx.bootstrap.llm.configured === false) {
      blocks.push(
        h(
          "div",
          { class: "notice warn" },
          h("strong", { text: "还没有配置模型" }),
          h("p", { class: "muted", text: "现在能看历史与账单，但发不出新任务。" }),
          h("button", { class: "btn primary", type: "button", onclick: () => openLlmSettings(ctx, paint) }, "现在就接一个"),
        ),
      );
    }

    if (data.schedule_error) {
      blocks.push(h("div", { class: "notice" }, h("p", { class: "muted", text: `定时任务读取异常：${data.schedule_error}` })));
    }

    // 1. 等你确认 —— 永远排最前
    if (data.waiting.length > 0) {
      blocks.push(
        section(
          "等你确认",
          ...data.waiting.map((item) => approvalCard(item, ctx, paint)),
        ),
      );
    }

    // 2. 正在做
    if (data.active.length > 0) {
      blocks.push(
        section(
          "正在做",
          ...data.active.map((item) =>
            h(
              "article",
              { class: "card live" },
              h("div", { class: "card-head" }, h("h3", { text: item.title }), badge(item.status)),
              h("p", { class: "muted", text: item.detail || "已经在跑，进度会自己更新。" }),
            ),
          ),
        ),
      );
    }

    // 3. 今天的结果（成功和没成的都摆出来，别让失败凭空消失）
    if (data.done.length > 0) {
      blocks.push(
        section(
          "今天的结果",
          ...data.done.map((item) =>
            h(
              "button",
              {
                class: "row",
                type: "button",
                onclick: () => showItem(item),
              },
              h("span", { class: "row-time", text: clock(item.at) }),
              h(
                "span",
                { class: "row-main" },
                h("span", { class: "row-title", text: item.title }),
                h("span", { class: "row-sub muted", text: item.detail || "没有留下说明" }),
              ),
              item.status !== "done"
                ? badge(item.status)
                : item.evidence.length
                  ? h("span", { class: "pill", text: `证据 ${item.evidence.length}` })
                  : h("span", { class: "pill quiet", text: "无证据" }),
            ),
          ),
        ),
      );
    }

    // 4. 接下来
    if (data.next.length > 0) {
      blocks.push(
        section(
          "接下来",
          ...data.next.map((item) =>
            h(
              "div",
              { class: "next" },
              h("span", { class: "next-time", text: item.at_local ?? "" }),
              h(
                "span",
                { class: "next-main" },
                h("span", { class: "row-title", text: item.name }),
                h("span", { class: "row-sub muted", text: item.plan || "按计划执行" }),
              ),
            ),
          ),
        ),
      );
    }

    // 5. 空状态：给可点的意图，而不是说明书
    if (data.empty && data.next.length === 0) {
      blocks.push(
        section(
          "从这三件小事开始",
          h("p", { class: "muted", text: "点一条就会填进对话框，你可以先改再发。" }),
          h(
            "div",
            { class: "examples" },
            ...ctx.bootstrap.examples.slice(0, 6).map((example) =>
              h(
                "button",
                {
                  class: "example",
                  type: "button",
                  onclick: () => {
                    seedDraft(example.text);
                    ctx.navigate("chat");
                  },
                },
                h("span", { class: "example-title", text: example.title }),
                h("span", { class: "example-why muted", text: example.why }),
              ),
            ),
          ),
        ),
      );
    }

    // 6. 今日花费
    blocks.push(
      h(
        "button",
        { class: "cost-strip", type: "button", onclick: () => ctx.navigate("billing") },
        h(
          "span",
          { class: "cost-main" },
          h("span", { class: "cost-label", text: "今天花费" }),
          h("span", { class: "cost-value", text: money(data.cost.today) }),
        ),
        h("span", { class: "cost-side muted", text: `${data.cost.calls} 次调用 · ${tokens(data.cost.tokens)} tokens` }),
        h("span", { class: "cost-month muted", text: `本月 ${money(data.cost.month)}` }),
      ),
    );

    if (data.cost.unpriced_calls > 0) {
      blocks.push(
        h("p", {
          class: "footnote",
          text: `今天有 ${data.cost.unpriced_calls} 次调用的模型没有价目，金额没算进去——账本不会把它记成 0。`,
        }),
      );
    }

    root.replaceChildren(h("div", { class: "stack" }, ...blocks));
  };

  await paint();
  const timer = window.setInterval(() => {
    if (document.visibilityState === "visible") void paint();
  }, 15000);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}

function approvalCard(item: ActivityItem, ctx: AppContext, repaint: () => Promise<void> | void): HTMLElement {
  const card = h(
    "article",
    { class: "card warn" },
    h(
      "div",
      { class: "card-head" },
      h("h3", { text: item.title }),
      h("span", { class: `pill risk risk-${item.risk ?? "other"}`, text: item.risk_label ?? item.tool ?? "会调用工具" }),
    ),
    h("p", { class: "why", text: item.why ?? "这一步会真的发生，允许之后才会继续。" }),
    h("p", { class: "muted small", text: when(item.at) }),
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          class: "btn primary",
          type: "button",
          onclick: async (event: Event) => {
            const button = event.currentTarget as HTMLButtonElement;
            button.disabled = true;
            try {
              await call("approvals/respond", { id: item.ref, approved: true });
              toast("已允许，它继续做了");
              await repaint();
            } catch (error) {
              toast((error as Error).message, "bad");
              button.disabled = false;
            }
          },
        },
        "允许",
      ),
      h(
        "button",
        {
          class: "btn",
          type: "button",
          onclick: () => rejectWithReason(item, repaint),
        },
        "不要",
      ),
      h("button", { class: "btn ghost", type: "button", onclick: () => ctx.navigate("activity") }, "看上下文"),
    ),
  );
  return card;
}

function showItem(item: ActivityItem): void {
  const body = h(
    "div",
    { class: "stack" },
    h("p", { class: "mono", text: `${item.kind} · ${item.ref}` }),
    h("pre", { class: "detail", text: item.detail || "没有更多细节" }),
    item.evidence.length
      ? h(
          "div",
          { class: "stack" },
          h("h3", { class: "sub-title", text: "证据" }),
          ...item.evidence.map((link) =>
            h("p", { class: "mono small" }, link.startsWith("http") ? h("a", { href: link, target: "_blank", rel: "noreferrer", text: link }) : link),
          ),
        )
      : h("p", { class: "muted", text: "这条没有留证据，只能算「它说做完了」。" }),
  );
  openModal(item.title, body);
}


function setupCard(
  items: ChecklistItem[],
  done: number,
  total: number,
  ctx: AppContext,
  repaint: () => Promise<void> | void,
): HTMLElement {
  const remaining = items.filter((item) => !item.done);
  return h(
    "section",
    { class: "section setup-card" },
    h(
      "div",
      { class: "setup-head" },
      h("h2", { class: "section-title", text: "上手还有几步" }),
      h("span", { class: "pill quiet", text: `${done}/${total}` }),
    ),
    h(
      "ol",
      { class: "checklist" },
      ...remaining.map((item) =>
        h(
          "li",
          { class: "check" },
          h("span", { class: "check-mark", text: "○" }),
          h(
            "span",
            { class: "check-main" },
            h("span", { class: "check-title", text: item.title }),
            h("span", { class: "check-detail muted small", text: item.detail }),
          ),
          h(
            "button",
            {
              class: "btn ghost small",
              type: "button",
              onclick: () => runChecklistAction(item.action, ctx, repaint),
            },
            ACTION_LABEL[item.action] ?? "去做",
          ),
        ),
      ),
    ),
  );
}

const ACTION_LABEL: Record<string, string> = {
  fill_llm: "填 key",
  open_chat: "去说一句",
  open_activity: "看活动",
  open_schedule: "建一个",
  show_budget: "看怎么设",
};

function runChecklistAction(action: string, ctx: AppContext, repaint: () => Promise<void> | void): void {
  if (action === "fill_llm") {
    openLlmSettings(ctx, repaint);
    return;
  }
  if (action === "open_chat") {
    ctx.navigate("chat");
    return;
  }
  if (action === "open_activity" || action === "open_schedule") {
    ctx.navigate("activity");
    return;
  }
  if (action === "show_budget") {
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

function rejectWithReason(item: ActivityItem, repaint: () => Promise<void> | void): void {
  const note = h("textarea", {
    class: "input",
    rows: 2,
    placeholder: "为什么不让它做（会记下来，下次它能看到）",
  }) as HTMLTextAreaElement;
  const confirm = h("button", { class: "btn danger", type: "button" }, "拒绝这一步") as HTMLButtonElement;
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try {
      await call("approvals/respond", {
        id: item.ref,
        approved: false,
        note: note.value.trim() || "在今日页拒绝",
      });
      toast("已拒绝，这一步不会发生");
      closeModal();
      await repaint();
    } catch (error) {
      toast((error as Error).message, "bad");
      confirm.disabled = false;
    }
  });
  openModal("不要这一步", h("div", { class: "stack" }, h("p", { class: "muted", text: item.why ?? item.title }), note, confirm));
}
