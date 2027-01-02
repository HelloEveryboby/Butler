import { call, type ChatJob, type ChatStep, type PendingAction, type PlanPanel } from "../api";
import { badge, clear, closeModal, h, openModal, toast, tokens } from "../ui";
import { openLlmSettings } from "./settings";
import { takeDraft, type AppContext } from "./today";

interface Turn {
  text: string;
  job: ChatJob | null;
}

const TERMINAL = new Set(["done", "failed", "stopped"]);


/** 仅在桌面精细指针下自动聚焦输入框。触屏/窄屏不抢焦点：
 *  手机浏览器会把可视视口顶到输入框并弹键盘，导致顶栏玻璃胶囊被推出屏幕。 */
export function autoFocusInput(input: HTMLTextAreaElement | null): void {
  if (!input) return;
  if (!window.matchMedia("(min-width: 720px) and (pointer: fine)").matches) return;
  input.focus({ preventScroll: true });
}

export async function renderChat(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;
  let activeJob: string | null = null;
  let timer = 0;
  const turns: Turn[] = [];
  // 计划面板里没提交的补充输入要跨轮询保住，否则 1 秒后就被重绘吃掉
  const planDrafts = new Map<string, string>();
  let lastPaint = "";

  const state = { busy: false };

  const composer = h(
    "div",
    { class: "composer" },
    h("textarea", {
      id: "chat-input",
      class: "input",
      rows: 2,
      placeholder: "说一件事，越具体越好。它会先看，再动；要改文件、发东西、花钱的时候会停下来问你。",
      "aria-label": "对话输入",
    }),
    h(
      "div",
      { class: "composer-actions" },
      h("span", { class: "muted small", id: "chat-hint", text: "Enter 发送，Shift+Enter 换行" }),
      h(
        "div",
        { class: "composer-buttons" },
        h("button", { id: "chat-stop", class: "btn", type: "button", disabled: true }, "停止"),
        h("button", { id: "chat-send", class: "btn primary", type: "button" }, "发给她"),
      ),
    ),
  );

  const thread = h("div", { class: "thread", id: "thread" });

  root.replaceChildren(
    h(
      "div",
      { class: "chat" },
      h("div", { class: "chat-scroll" }, thread),
      composer,
    ),
  );

  const input = root.querySelector<HTMLTextAreaElement>("#chat-input");
  const sendBtn = root.querySelector<HTMLButtonElement>("#chat-send");
  const stopBtn = root.querySelector<HTMLButtonElement>("#chat-stop");
  const hint = root.querySelector<HTMLElement>("#chat-hint");

  if (ctx.bootstrap.llm.configured === false) {
    thread.append(
      h(
        "div",
        { class: "notice warn" },
        h("strong", { text: "还没有可用的模型" }),
        h("p", { class: "muted", text: `当前模型：${ctx.bootstrap.llm.model}。接一个就能开始，不用回终端。` }),
        h(
          "button",
          {
            class: "btn primary",
            type: "button",
            onclick: () => openLlmSettings(ctx, () => ctx.navigate("chat")),
          },
          "现在就接一个",
        ),
      ),
    );
  }

  // 历史摘要要一直留在输入框上面：paintTurns 会清空 thread 重画当前对话，
  // 不把它单独记下来的话，初始化那一次 paintTurns 就会把历史冲掉。
  let pastNode: HTMLElement | null = null;
  try {
    const history = await call<{ jobs: ChatJob[] }>("chat/history", { limit: 8 });
    if (history.jobs.length > 0) {
      const past = h(
        "details",
        { class: "past" },
        h("summary", { text: `前面还有 ${history.jobs.length} 件事` }),
        ...history.jobs.map((job) =>
          h(
            "button",
            {
              class: "row",
              type: "button",
              onclick: () =>
                openModal(job.text, h("pre", { class: "detail", text: job.result || job.error || "没有留下结果" })),
            },
            h("span", { class: "row-time", text: job.status === "done" ? "完成" : "未完成" }),
            h("span", { class: "row-main" }, h("span", { class: "row-title", text: job.text })),
            badge(job.status),
          ),
        ),
      );
      pastNode = past;
    }
  } catch {
    /* 历史读不到不影响发新任务 */
  }

  const draft = takeDraft();
  if (draft && input) input.value = draft;

  // 还没开始聊时给三条可点的开场白：比一大片空白更像「有人在这儿等着」
  const examples = (ctx.bootstrap.examples ?? []).slice(0, 3);
  const emptyNode =
    examples.length > 0
      ? h(
          "div",
          { class: "chat-empty" },
          h(
            "div",
            { class: "chat-empty-icon", "aria-hidden": "true", html: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7.5A3.5 3.5 0 0 1 7.5 4h9A3.5 3.5 0 0 1 20 7.5v6A3.5 3.5 0 0 1 16.5 17H11l-4.5 3.2V17h-.5A3.5 3.5 0 0 1 4 13.5z"/><path d="M8.5 9h7M8.5 12h4.5"/></svg>' },
          ),
          h("p", { class: "chat-empty-title", text: "想让它做什么？" }),
          h("p", { class: "chat-empty-sub muted", text: "点一条填进输入框，你可以先改再发。" }),
          h(
            "div",
            { class: "chat-suggestions" },
            ...examples.map((example) =>
              h(
                "button",
                {
                  class: "chat-suggestion",
                  type: "button",
                  onclick: () => {
                    if (input) {
                      input.value = example.text;
                      input.focus({ preventScroll: true });
                    }
                  },
                },
                h("span", { class: "cs-title", text: example.title }),
                h("span", { class: "cs-why muted", text: example.why }),
              ),
            ),
          ),
        )
      : null;

  const paintTurns = (): void => {
    // 轮询会一直重绘；内容没变就不动 DOM，否则用户正在输入的自定义框会被清空
    const signature = JSON.stringify(
      turns.map((turn) => [
        turn.text,
        turn.job
          ? [
              turn.job.status,
              turn.job.step_count,
              turn.job.result,
              turn.job.error,
              turn.job.pending?.length ?? 0,
              turn.job.turns?.length ?? 0,
              turn.job.plan
                ? [
                    turn.job.plan.active_tab,
                    turn.job.plan.progress.decided,
                    turn.job.plan.options.map((option) => option.checked),
                    turn.job.plan.custom_input.value,
                    turn.job.plan.actions.start,
                    turn.job.plan.actions.back,
                  ]
                : null,
              turn.job.plan_overview
                ? [
                    turn.job.plan_overview.can_rollback,
                    turn.job.plan_overview.items.map((item) => item.status),
                  ]
                : null,
            ]
          : null,
      ]),
    );
    if (signature === lastPaint) return;
    lastPaint = signature;
    clear(thread);
    if (pastNode) thread.append(pastNode);
    if (turns.length === 0 && emptyNode) thread.append(emptyNode);
    for (const turn of turns) {
      thread.append(
        h("div", { class: "bubble user" }, h("p", { text: turn.text })),
      );
      if (turn.job) thread.append(renderJob(turn.job));
    }
    // 没有对话时停在顶部让空状态标题和开场建议露出来；有对话才滚到最新一条
    const empty = turns.length === 0;
    thread.scrollTop = empty ? 0 : thread.scrollHeight;
    const scroller = root.querySelector<HTMLElement>(".chat-scroll");
    if (scroller) scroller.scrollTop = empty ? 0 : scroller.scrollHeight;
  };

  const renderJob = (job: ChatJob): HTMLElement => {
    const steps = job.steps ?? [];
    const pending = job.pending ?? [];
    const node = h(
      "div",
      { class: "bubble agent" },
      h(
        "div",
        { class: "bubble-head" },
        h("span", { class: "agent-name", text: "管家" }),
        badge(job.status),
      ),
      pending.length > 0 ? h("div", { class: "stack" }, ...pending.map((item) => pendingCard(item, () => void poll()))) : null,
      job.plan ? planCard(job.plan, job.job_id, () => void poll()) : planStrip(job, () => void poll()),
      job.result ? h("p", { class: "result", text: job.result }) : null,
      job.error ? h("p", { class: "error-text", text: job.error }) : null,
      (job.turns ?? []).length > 0 ? changedCard(job, () => void poll()) : null,
      steps.length > 0
        ? h(
            "details",
            { class: "steps", open: !TERMINAL.has(job.status) },
            h("summary", { text: `它做了什么（${steps.length} 步）` }),
            h("ol", { class: "step-list" }, ...steps.map((step) => stepRow(step))),
          )
        : null,
      job.usage && Object.keys(job.usage).length > 0 ? usageLine(job) : null,
    );
    return node;
  };

  const stepRow = (step: ChatStep): HTMLElement => {
    const tone =
      step.kind === "error" || step.kind === "denied"
        ? "bad"
        : step.kind === "waiting"
          ? "warn"
          : step.kind === "tool"
            ? "live"
            : "idle";
    return h(
      "li",
      { class: `step ${tone}` },
      h("span", { class: "step-title", text: step.title }),
      step.detail
        ? h("button", {
            class: "step-detail",
            type: "button",
            text: step.detail,
            onclick: () => openModal(step.title, h("pre", { class: "detail", text: step.detail })),
          })
        : null,
    );
  };

  const usageLine = (job: ChatJob): HTMLElement => {
    const usage = job.usage as { total_tokens?: number; calls?: number; cost_by_currency?: Record<string, number> };
    const cost = Object.entries(usage.cost_by_currency ?? {});
    const costText = cost.length
      ? cost.map(([currency, value]) => `${value.toFixed(4)} ${currency}`).join(" + ")
      : "未计价模型";
    return h("p", {
      class: "usage muted small",
      text: `这一轮 ${tokens(usage.total_tokens)} tokens · ${usage.calls ?? 0} 次调用 · ${costText}`,
    });
  };

  const pendingCard = (item: PendingAction, refresh: () => void): HTMLElement =>
    h(
      "div",
      { class: "approve" },
      h(
        "div",
        { class: "approve-head" },
        h("p", { class: "approve-title", text: item.summary || `调用 ${item.tool}` }),
        h("span", { class: `pill risk risk-${item.risk ?? "other"}`, text: item.risk_label ?? "会调用工具" }),
      ),
      h("p", { class: "why", text: item.why ?? "这一步会真的发生，允许之后才会继续。" }),
      h(
        "div",
        { class: "card-actions" },
        h(
          "button",
          {
            class: "btn primary",
            type: "button",
            onclick: async () => {
              try {
                await call("approvals/respond", { id: item.id, approved: true });
                refresh();
              } catch (error) {
                toast((error as Error).message, "bad");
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
            onclick: () => rejectPending(item, refresh),
          },
          "不要",
        ),
      ),
    );

  /** 计划模式的选项卡：上面选工作项，中间单选/多选，下面补一句选项里没有的。 */
  const planCard = (plan: PlanPanel, jobId: string, refresh: () => void): HTMLElement => {
    const act = async (action: string, payload: Record<string, unknown>): Promise<void> => {
      try {
        await call(action, { job_id: jobId, ...payload });
        refresh();
      } catch (error) {
        toast((error as Error).message, "bad");
      }
    };
    const chosen = plan.options.filter((option) => option.checked).map((option) => option.id);
    const toggle = (optionId: string): void => {
      const next =
        plan.selection === "multi"
          ? chosen.includes(optionId)
            ? chosen.filter((id) => id !== optionId)
            : [...chosen, optionId]
          : chosen.includes(optionId)
            ? []
            : [optionId];
      void act("plan/choose", { item_id: plan.active_tab, options: next });
    };

    const custom = h("textarea", {
      class: "input",
      rows: 2,
      placeholder: plan.custom_input.placeholder,
      "aria-label": "补充要求",
    });
    custom.value = planDrafts.get(jobId) ?? plan.custom_input.value;
    custom.addEventListener("input", () => planDrafts.set(jobId, custom.value));

    return h(
      "div",
      { class: "plan" },
      h(
        "div",
        { class: "plan-head" },
        h("p", { class: "plan-title", text: "先定方向，再动手" }),
        h("span", {
          class: "muted small",
          text: `已定 ${plan.progress.decided}/${plan.progress.total}`,
        }),
      ),
      h("p", { class: "why", text: plan.goal }),
      h(
        "div",
        { class: "plan-tabs", role: "tablist" },
        ...plan.tabs.map((tab) =>
          h(
            "button",
            {
              class: `plan-tab${tab.active ? " active" : ""}${tab.status === "pending" ? "" : " settled"}`,
              type: "button",
              role: "tab",
              "aria-selected": tab.active ? "true" : "false",
              onclick: () => void act("plan/focus", { item_id: tab.id }),
            },
            tab.title,
            tab.chosen > 0 ? h("span", { class: "plan-tab-count", text: String(tab.chosen) }) : null,
          ),
        ),
      ),
      h(
        "div",
        { class: "plan-question" },
        h("span", { class: "plan-question-text", text: plan.question }),
        h("span", { class: "pill", text: plan.selection_label }),
      ),
      plan.hint ? h("p", { class: "muted small", text: plan.hint }) : null,
      h(
        "div",
        { class: "plan-options" },
        ...plan.options.map((option) =>
          h(
            "label",
            { class: `plan-option${option.checked ? " checked" : ""}` },
            h("input", {
              type: plan.selection === "multi" ? "checkbox" : "radio",
              name: `plan-${jobId}`,
              checked: option.checked,
              onchange: () => toggle(option.id),
            }),
            h("span", { class: "plan-option-label", text: option.label }),
            option.detail ? h("span", { class: "plan-option-detail", text: option.detail }) : null,
          ),
        ),
      ),
      h(
        "div",
        { class: "plan-custom" },
        custom,
        h(
          "button",
          {
            class: "btn",
            type: "button",
            onclick: () => {
              planDrafts.delete(jobId);
              void act("plan/choose", {
                item_id: plan.active_tab,
                options: chosen,
                custom: custom.value.trim(),
              });
            },
          },
          "记下这句",
        ),
      ),
      h(
        "div",
        { class: "card-actions" },
        h(
          "button",
          {
            class: "btn primary",
            type: "button",
            disabled: !plan.actions.start,
            onclick: () => void act("plan/start", {}),
          },
          "开始执行",
        ),
        h(
          "button",
          {
            class: "btn",
            type: "button",
            disabled: !plan.actions.back,
            onclick: () => void act("plan/back", {}),
          },
          "上一步",
        ),
        h(
          "button",
          {
            class: "btn",
            type: "button",
            disabled: !plan.actions.skip,
            onclick: () => void act("plan/skip", { item_id: plan.active_tab }),
          },
          "跳过这项",
        ),
      ),
    );
  };

  /** 已经开工但方向要改：给一条窄条，点哪项就回滚到哪项之前重新选。 */
  const planStrip = (job: ChatJob, refresh: () => void): HTMLElement | null => {
    const overview = job.plan_overview;
    if (!overview || !overview.can_rollback || overview.items.length === 0) return null;
    const act = async (itemId: string): Promise<void> => {
      try {
        await call("plan/rollback", { job_id: job.job_id, item_id: itemId });
        refresh();
      } catch (error) {
        toast((error as Error).message, "bad");
      }
    };
    return h(
      "div",
      { class: "plan-strip" },
      h("span", { class: "muted small", text: "方向要改？回滚到：" }),
      ...overview.items.map((item) =>
        h(
          "button",
          {
            class: "plan-strip-btn",
            type: "button",
            title: `回到「${item.title}」重新选`,
            onclick: () => void act(item.id),
          },
          item.title,
        ),
      ),
    );
  };

  const poll = async (): Promise<void> => {
    if (!activeJob) return;
    try {
      const data = await call<{ job: ChatJob }>("chat/poll", { job_id: activeJob });
      if (disposed) return;
      const turn = turns[turns.length - 1];
      if (turn) turn.job = data.job;
      paintTurns();
      const status = data.job.status;
      const running = !TERMINAL.has(status);
      if (sendBtn) sendBtn.disabled = running;
      if (stopBtn) stopBtn.disabled = !running;
      if (hint) {
        hint.textContent =
          status === "waiting_plan"
            ? "它把这件事拆成了几步，先选方向"
            : status === "waiting_confirm"
              ? "它在等你点头，确认后才会继续"
              : running
                ? "正在做，可以随时停"
                : "Enter 发送，Shift+Enter 换行";
      }
      if (running) {
        timer = window.setTimeout(
          () => void poll(),
          status === "waiting_confirm" || status === "waiting_plan" ? 1500 : 1200,
        );
      }
    } catch (error) {
      toast((error as Error).message, "bad");
      timer = window.setTimeout(() => void poll(), 2000);
    }
  };

  const submit = async (): Promise<void> => {
    const text = (input?.value ?? "").trim();
    if (!text || state.busy) return;
    state.busy = true;
    if (input) input.value = "";
    turns.push({ text, job: null });
    paintTurns();
    try {
      const data = await call<{ job: ChatJob }>("chat/start", { text });
      activeJob = data.job.job_id;
      turns[turns.length - 1].job = data.job;
      paintTurns();
      if (sendBtn) sendBtn.disabled = true;
      if (stopBtn) stopBtn.disabled = false;
      timer = window.setTimeout(() => void poll(), 800);
    } catch (error) {
      const message = (error as Error).message;
      turns[turns.length - 1].job = {
        job_id: "local",
        text,
        session_id: "",
        status: "failed",
        started_at: Date.now() / 1000,
        ended_at: Date.now() / 1000,
        result: "",
        stop_reason: "",
        error: message,
        usage: {},
        step_count: 0,
      };
      paintTurns();
      toast(message, "bad");
    } finally {
      state.busy = false;
      if (sendBtn) sendBtn.disabled = false;
      autoFocusInput(input);
    }
  };

  sendBtn?.addEventListener("click", () => void submit());
  stopBtn?.addEventListener("click", async () => {
    if (!activeJob) return;
    try {
      await call("chat/stop", { job_id: activeJob });
      toast("已请求停下，当前工具跑完就停");
      timer = window.setTimeout(() => void poll(), 600);
    } catch (error) {
      toast((error as Error).message, "bad");
    }
  });
  input?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  });

  paintTurns();
  autoFocusInput(input);

  return () => {
    disposed = true;
    window.clearTimeout(timer);
  };
}


/** 结果之后最重要的一件事：这次到底动了什么，能不能退回去。 */
function changedCard(job: ChatJob, repaint: () => void): HTMLElement {
  const turns = job.turns ?? [];
  const files = job.changed_files ?? turns.reduce((sum, turn) => sum + (turn.files || 0), 0);
  const first = turns[0];
  return h(
    "div",
    { class: "changed" },
    h("p", { class: "changed-title", text: `这次改了 ${files} 个文件（${turns.length} 轮）` }),
    h("pre", { class: "detail small", text: turns.flatMap((turn) => turn.paths).slice(0, 6).join("\n") }),
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          class: "btn",
          type: "button",
          onclick: async () => {
            try {
              const diff = await call<{ diff: string }>("activity/diff", {
                turn: first.turn,
                session_id: job.session_id,
              });
              openModal("这次改动", h("pre", { class: "detail", text: diff.diff }));
            } catch (error) {
              toast((error as Error).message, "bad");
            }
          },
        },
        "看改动",
      ),
      h(
        "button",
        {
          class: "btn danger",
          type: "button",
          onclick: () => rewindJob(job, repaint),
        },
        "撤回这些改动",
      ),
    ),
  );
}

function rewindJob(job: ChatJob, repaint: () => void): void {
  const turns = job.turns ?? [];
  const run = async (): Promise<void> => {
    try {
      let total = 0;
      for (const turn of turns) {
        const result = await call<{ count: number }>("activity/rewind", {
          turn: turn.turn,
          session_id: job.session_id,
          confirm: true,
        });
        total += result.count ?? 0;
      }
      toast(`已恢复 ${total} 个文件`);
      closeModal();
      repaint();
    } catch (error) {
      toast((error as Error).message, "bad");
    }
  };
  openModal(
    "撤回这次的改动",
    h(
      "div",
      { class: "stack" },
      h("p", {
        text: `会把这次涉及 ${turns.length} 轮、${job.changed_files ?? 0} 个文件恢复成动手之前的样子。新文件会被删掉。`,
      }),
      h("pre", { class: "detail", text: turns.flatMap((turn) => turn.paths).join("\n") }),
      h("button", { class: "btn danger", type: "button", onclick: () => void run() }, "确认撤回"),
    ),
  );
}

function rejectPending(item: PendingAction, refresh: () => void): void {
  const note = h("textarea", {
    class: "input",
    rows: 2,
    placeholder: "为什么不让它做（会记下来）",
  }) as HTMLTextAreaElement;
  const confirm = h("button", { class: "btn danger", type: "button" }, "拒绝") as HTMLButtonElement;
  confirm.addEventListener("click", async () => {
    try {
      await call("approvals/respond", {
        id: item.id,
        approved: false,
        note: note.value.trim() || "在对话里拒绝",
      });
      closeModal();
      refresh();
    } catch (error) {
      toast((error as Error).message, "bad");
    }
  });
  openModal(
    `不要：${item.risk_label ?? item.tool}`,
    h("div", { class: "stack" }, h("p", { class: "muted", text: item.summary }), note, confirm),
  );
}
