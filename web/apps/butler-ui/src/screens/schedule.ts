import { callModule, type ScheduleRun, type ScheduleTask } from "../api";
import { badge, closeModal, h, openModal, toast, when } from "../ui";

/**
 * 定时任务：面板里唯一「不看着也会发生」的东西，所以必须能建、能停、能追。
 *
 * 参数格式跟 `schedule` 模块一致（daily/weekly 用 HH:MM，一周从周日=0 起算），
 * 不在这里另造一套时间语法——否则工具层和页面迟早对不上。
 */

const KINDS = [
  { value: "daily", label: "每天" },
  { value: "weekdays", label: "工作日" },
  { value: "weekly", label: "每周" },
  { value: "once", label: "只做一次" },
  { value: "every_minutes", label: "每隔 N 分钟" },
] as const;

const WEEK_LABELS = ["日", "一", "二", "三", "四", "五", "六"];

const NOTIFY = [
  { value: "important", label: "只在有重要结果时告诉我" },
  { value: "every", label: "每次跑完都告诉我" },
  { value: "failures", label: "只在失败时告诉我" },
  { value: "off", label: "不用通知" },
] as const;

export async function loadTasks(): Promise<ScheduleTask[]> {
  try {
    const data = await callModule<{ tasks: ScheduleTask[] }>("schedule", "list", {});
    return (data.tasks ?? []).filter((task) => !task.deleted);
  } catch (error) {
    throw new Error((error as Error).message);
  }
}

export function scheduleSection(
  tasks: ScheduleTask[],
  error: string | null,
  refresh: () => Promise<void> | void,
): HTMLElement {
  const head = h(
    "div",
    { class: "section-head" },
    h("h2", { class: "section-title", text: "定时任务" }),
    h("button", { class: "btn primary small", type: "button", onclick: () => openScheduleCreate(refresh) }, "新建"),
  );

  if (error) {
    return h("section", { class: "section" }, head, h("p", { class: "notice warn", text: `读不到定时任务：${error}` }));
  }

  if (tasks.length === 0) {
    return h(
      "section",
      { class: "section" },
      head,
      h(
        "div",
        { class: "empty slim" },
        h("p", { class: "empty-title", text: "还没有交代过到点要做的事" }),
        h("p", { class: "muted", text: "比如「每天早上 8 点把下载文件夹理一遍，动之前先列清单」。到点它自己跑，做完留证据。" }),
        h(
          "div",
          { class: "empty-actions" },
          h("button", { class: "btn", type: "button", onclick: () => openScheduleCreate(refresh) }, "建一个"),
        ),
      ),
    );
  }

  return h(
    "section",
    { class: "section" },
    head,
    h(
      "div",
      { class: "stack tight" },
      ...tasks.map((task) => taskCard(task, refresh)),
    ),
  );
}

function taskCard(task: ScheduleTask, refresh: () => Promise<void> | void): HTMLElement {
  const next = task.enabled ? task.next_run_local ?? (task.next_run ? when(task.next_run) : "未排期") : "已暂停";
  return h(
    "div",
    { class: `card task${task.enabled ? "" : " paused"}` },
    h(
      "div",
      { class: "card-head" },
      h("h3", { text: task.name }),
      task.last_status ? badge(task.last_status) : null,
    ),
    h("p", { class: "task-plan", text: task.plan || task.description || task.prompt }),
    h(
      "p",
      { class: "muted small" },
      h("span", { text: `下次：${next}` }),
      task.last_run_local ? h("span", { text: ` · 上次：${task.last_run_local}` }) : null,
      task.policy_text ? h("span", { text: ` · ${task.policy_text}` }) : null,
    ),
    task.last_error ? h("p", { class: "error-text small", text: task.last_error }) : null,
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          class: "btn small",
          type: "button",
          onclick: async (event: Event) => {
            const button = event.currentTarget as HTMLButtonElement;
            button.disabled = true;
            try {
              await callModule("schedule", "control", {
                task_id: task.id,
                action: task.enabled ? "pause" : "resume",
              });
              toast(task.enabled ? "已暂停" : "已恢复");
              await refresh();
            } catch (error) {
              toast((error as Error).message, "bad");
              button.disabled = false;
            }
          },
        },
        task.enabled ? "暂停" : "恢复",
      ),
      h(
        "button",
        {
          class: "btn small",
          type: "button",
          onclick: async (event: Event) => {
            const button = event.currentTarget as HTMLButtonElement;
            button.disabled = true;
            toast("已经让它开始跑，稍后在这里看结果");
            try {
              await callModule("schedule", "run_now", { task_id: task.id });
              await refresh();
            } catch (error) {
              toast((error as Error).message, "bad");
            } finally {
              button.disabled = false;
            }
          },
        },
        "立即跑一次",
      ),
      h("button", { class: "btn small", type: "button", onclick: () => openRuns(task) }, "运行记录"),
      h(
        "button",
        {
          class: "btn small ghost",
          type: "button",
          onclick: () => openDelete(task, refresh),
        },
        "删掉",
      ),
    ),
  );
}

function openDelete(task: ScheduleTask, refresh: () => Promise<void> | void): void {
  const confirm = h("button", { class: "btn danger", type: "button" }, "确认删掉") as HTMLButtonElement;
  confirm.addEventListener("click", async () => {
    confirm.disabled = true;
    try {
      await callModule("schedule", "control", { task_id: task.id, action: "delete" });
      toast("已删掉，以后不会再跑");
      closeModal();
      await refresh();
    } catch (error) {
      toast((error as Error).message, "bad");
      confirm.disabled = false;
    }
  });
  openModal(
    `删掉「${task.name}」`,
    h(
      "div",
      { class: "stack" },
      h("p", { text: "删掉之后不会再触发；已经跑过的记录还留着，可以查。" }),
      confirm,
    ),
  );
}

async function openRuns(task: ScheduleTask): Promise<void> {
  const body = h("div", { class: "stack" }, h("p", { class: "muted", text: "正在读运行记录…" }));
  openModal(`「${task.name}」的运行记录`, body);
  try {
    const data = await callModule<{ runs: ScheduleRun[] }>("schedule", "runs", { task_id: task.id, limit: 20 });
    const runs = data.runs ?? [];
    if (runs.length === 0) {
      body.replaceChildren(h("p", { class: "muted", text: "还没跑过。点「立即跑一次」可以先试。" }));
      return;
    }
    body.replaceChildren(
      ...runs.map((run) =>
        h(
          "div",
          { class: "run" },
          h(
            "div",
            { class: "run-head" },
            badge(run.status),
            h("span", { class: "muted small", text: run.started_at ? when(run.started_at) : "" }),
            run.duration_ms ? h("span", { class: "muted small", text: `${Math.round(run.duration_ms / 1000)} 秒` }) : null,
          ),
          run.output ? h("p", { class: "run-text", text: run.output.slice(0, 400) }) : null,
          run.error ? h("p", { class: "error-text small", text: run.error }) : null,
          run.evidence?.length
            ? h(
                "button",
                {
                  class: "link small",
                  type: "button",
                  text: `${run.evidence.length} 条证据`,
                  onclick: () =>
                    openModal("证据", h("div", { class: "stack" }, ...run.evidence.map((line) => h("p", { class: "mono small", text: line })))),
                },
              )
            : h("span", { class: "muted small", text: "没有留证据" }),
        ),
      ),
    );
  } catch (error) {
    body.replaceChildren(h("p", { class: "error-text", text: (error as Error).message }));
  }
}

function openScheduleCreate(refresh: () => Promise<void> | void): void {
  const nameInput = h("input", { class: "input", type: "text", placeholder: "给它起个名，例如「早上理下载夹」" }) as HTMLInputElement;
  const promptInput = h("textarea", {
    class: "input",
    rows: 3,
    placeholder: "到点要它做什么，越具体越好。要动文件就写「先列清单，等我确认再动」。",
  }) as HTMLTextAreaElement;

  const kindSelect = h("select", { class: "input", "aria-label": "多久一次" }) as HTMLSelectElement;
  for (const kind of KINDS) kindSelect.append(h("option", { value: kind.value, text: kind.label }));

  const timeInput = h("input", { class: "input", type: "time", value: "09:00" }) as HTMLInputElement;
  const minutesInput = h("input", { class: "input", type: "number", min: "5", value: "60" }) as HTMLInputElement;
  const onceInput = h("input", { class: "input", type: "datetime-local" }) as HTMLInputElement;

  const weekdays = new Set<number>([1]);
  const weekdayRow = h(
    "div",
    { class: "weekdays" },
    ...WEEK_LABELS.map((label, index) =>
      h(
        "button",
        {
          class: `chip${weekdays.has(index) ? " on" : ""}`,
          type: "button",
          onclick: (event: Event) => {
            const button = event.currentTarget as HTMLButtonElement;
            if (weekdays.has(index)) weekdays.delete(index);
            else weekdays.add(index);
            button.className = `chip${weekdays.has(index) ? " on" : ""}`;
          },
        },
        label,
      ),
    ),
  );

  const notifySelect = h("select", { class: "input", "aria-label": "通知" }) as HTMLSelectElement;
  for (const option of NOTIFY) notifySelect.append(h("option", { value: option.value, text: option.label }));

  const whenRow = h("div", { class: "field" });
  const weekRow = h("div", { class: "field" });
  const minuteRow = h("div", { class: "field" });
  const onceRow = h("div", { class: "field" });

  const syncFields = (): void => {
    const kind = kindSelect.value;
    whenRow.hidden = !["daily", "weekdays", "weekly"].includes(kind);
    weekRow.hidden = kind !== "weekly";
    minuteRow.hidden = kind !== "every_minutes";
    onceRow.hidden = kind !== "once";
  };
  kindSelect.addEventListener("change", syncFields);

  whenRow.append(h("span", { class: "field-label", text: "几点" }), timeInput);
  weekRow.append(h("span", { class: "field-label", text: "哪几天" }), weekdayRow);
  minuteRow.append(h("span", { class: "field-label", text: "间隔（分钟）" }), minutesInput);
  onceRow.append(h("span", { class: "field-label", text: "什么时候" }), onceInput);
  syncFields();

  const submit = h("button", { class: "btn primary", type: "button" }, "建好") as HTMLButtonElement;
  submit.addEventListener("click", async () => {
    const name = nameInput.value.trim();
    const prompt = promptInput.value.trim();
    if (!name || !prompt) {
      toast("名字和要做的事都得填", "bad");
      return;
    }
    const kind = kindSelect.value;
    const payload: Record<string, unknown> = {
      name,
      prompt,
      kind,
      mode: "standalone",
      notify_policy: notifySelect.value,
      timezone: "Asia/Shanghai",
    };
    if (["daily", "weekdays", "weekly"].includes(kind)) payload.at = timeInput.value || "09:00";
    if (kind === "weekly") payload.weekdays = [...weekdays].sort((a, b) => a - b);
    if (kind === "every_minutes") payload.minutes = Number(minutesInput.value || 60);
    if (kind === "once") {
      if (!onceInput.value) {
        toast("选一个时间", "bad");
        return;
      }
      payload.at = onceInput.value.replace("T", " ");
    }

    submit.disabled = true;
    try {
      await callModule("schedule", "create", payload);
      toast("建好了，到点它会自己跑");
      closeModal();
      await refresh();
    } catch (error) {
      toast((error as Error).message, "bad");
      submit.disabled = false;
    }
  });

  openModal(
    "交代一件到点要做的事",
    h(
      "div",
      { class: "stack form" },
      h("label", { class: "field" }, h("span", { class: "field-label", text: "名字" }), nameInput),
      h("label", { class: "field" }, h("span", { class: "field-label", text: "要做的事" }), promptInput),
      h("label", { class: "field" }, h("span", { class: "field-label", text: "多久一次" }), kindSelect),
      whenRow,
      weekRow,
      minuteRow,
      onceRow,
      h("label", { class: "field" }, h("span", { class: "field-label", text: "跑完怎么告诉我" }), notifySelect),
      h("p", {
        class: "muted small",
        text: "它会照「执行策略」跑：能领免费的东西，不能花钱；碰到付款、下单会停下来等你确认。",
      }),
      submit,
    ),
  );
  nameInput.focus();
}
