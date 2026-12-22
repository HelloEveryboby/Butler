import { call, type BillingData, type PeriodStats } from "../api";
import { empty, formatAmount, h, money, section, tokens, when } from "../ui";
import type { AppContext } from "./today";

export async function renderBilling(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;

  const paint = async (): Promise<void> => {
    let data: BillingData;
    try {
      data = await call<BillingData>("billing", { days: 14 });
    } catch (error) {
      root.replaceChildren(
        empty("读不到账单", (error as Error).message, [
          h("button", { class: "btn", type: "button", onclick: () => void paint() }, "重试"),
        ]),
      );
      return;
    }
    if (disposed) return;
    ctx.setSub(`本月 ${money(data.month.cost)} · ${data.month.calls} 次调用`);

    const blocks: HTMLElement[] = [];

    blocks.push(
      h(
        "div",
        { class: "totals" },
        totalCard("今天", data.today),
        totalCard("本月", data.month),
      ),
    );

    const budget = data.budget;
    const hasBudget = budget.max_cost > 0 || budget.max_tokens > 0;
    blocks.push(
      h(
        "div",
        { class: hasBudget ? "notice" : "notice warn" },
        h("strong", { text: hasBudget ? "预算已经设了上限" : "还没有设预算上限" }),
        h("p", {
          class: "muted",
          text: hasBudget
            ? `单任务超过 ${budget.max_cost > 0 ? `${budget.max_cost} 元` : ""}${budget.max_cost > 0 && budget.max_tokens > 0 ? " 或 " : ""}${budget.max_tokens > 0 ? `${budget.max_tokens} tokens` : ""} 会就地停下，状态记成 budget_exceeded。`
            : "在 config/config.yaml 里设 agent.max_cost（元）或 agent.max_tokens，超了就停。不设的话，一个跑飞的循环会一直花下去。",
        }),
      ),
    );

    if (data.empty) {
      blocks.push(
        empty("还没有账", data.hint || "跑一次对话或一个定时任务，这里就会出现逐次的 token 与金额。", [
          h("button", { class: "btn", type: "button", onclick: () => ctx.navigate("chat") }, "去说一句话"),
        ]),
      );
      root.replaceChildren(h("div", { class: "stack" }, ...blocks));
      return;
    }

    if (data.by_day.length > 0) {
      const max = Math.max(...data.by_day.map((day) => day.tokens), 1);
      blocks.push(
        section(
          `近 ${data.window_days} 天`,
          h(
            "div",
            { class: "bars" },
            ...data.by_day.map((day) => {
              const cost = money(day.cost);
              return h(
                "div",
                { class: "bar-row" },
                h("span", { class: "bar-label", text: day.day.slice(5) }),
                h("progress", { class: "bar", max, value: day.tokens }),
                h("span", { class: "bar-value muted small", text: `${tokens(day.tokens)} · ${cost}` }),
              );
            }),
          ),
        ),
      );
    }

    if (data.by_model.length > 0) {
      blocks.push(
        section(
          "按模型",
          h(
            "table",
            { class: "table" },
            h(
              "thead",
              {},
              h("tr", {}, h("th", { text: "模型" }), h("th", { text: "调用" }), h("th", { text: "tokens" }), h("th", { text: "金额" })),
            ),
            h(
              "tbody",
              {},
              ...data.by_model.map((row) =>
                h(
                  "tr",
                  {},
                  h("td", { text: row.model }),
                  h("td", { text: row.calls }),
                  h("td", { text: tokens(row.tokens) }),
                  h("td", { text: money(row.cost) }),
                ),
              ),
            ),
          ),
        ),
      );
    }

    if (data.by_task.length > 0) {
      blocks.push(
        section(
          "按事情",
          h(
            "table",
            { class: "table" },
            h(
              "thead",
              {},
              h("tr", {}, h("th", { text: "事情" }), h("th", { text: "调用" }), h("th", { text: "tokens" }), h("th", { text: "金额" })),
            ),
            h(
              "tbody",
              {},
              ...data.by_task.map((row) =>
                h(
                  "tr",
                  {},
                  h("td", { class: "wrap", text: row.task }),
                  h("td", { text: row.calls }),
                  h("td", { text: tokens(row.tokens) }),
                  h("td", { text: money(row.cost) }),
                ),
              ),
            ),
          ),
        ),
      );
    }

    if (data.recent.length > 0) {
      blocks.push(
        section(
          "最近 20 次",
          h(
            "div",
            { class: "recent" },
            ...data.recent.map((item) =>
              h(
                "div",
                { class: "recent-row" },
                h("span", { class: "recent-time muted small", text: when(item.at) }),
                h("span", { class: "recent-task", text: item.task || "未命名" }),
                h("span", { class: "recent-model muted small", text: item.model }),
                h("span", { class: "recent-cost", text: item.cost ? `${formatAmount(item.cost.total)} ${item.cost.currency}` : "未计价" }),
              ),
            ),
          ),
        ),
      );
    }

    blocks.push(
      h("p", {
        class: "footnote",
        text: `账本文件：${data.path}。每次调用都按官方价目单独结算，阶梯价与峰谷价按当时口径记，未定价的模型留空而不是记 0。`,
      }),
    );

    root.replaceChildren(h("div", { class: "stack" }, ...blocks));
  };

  await paint();
  const timer = window.setInterval(() => {
    if (document.visibilityState === "visible") void paint();
  }, 30000);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}

function totalCard(label: string, stats: PeriodStats): HTMLElement {
  return h(
    "div",
    { class: "total-card" },
    h("span", { class: "total-label", text: label }),
    h("strong", { class: "total-value", text: money(stats.cost) }),
    h("span", { class: "muted small", text: `${stats.calls} 次 · ${tokens(stats.tokens)} tokens` }),
  );
}
