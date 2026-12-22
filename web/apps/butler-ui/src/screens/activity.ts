import { call, type ActivityData, type ActivityItem, type ScheduleTask } from "../api";
import { badge, clock, empty, h, openModal, section, toast, when } from "../ui";
import { loadTasks, scheduleSection } from "./schedule";
import type { AppContext } from "./today";

const KIND_LABEL: Record<string, string> = {
  run: "定时任务",
  chat: "对话",
  approval: "确认",
  edit: "改文件",
};

export async function renderActivity(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;

  let tasks: ScheduleTask[] = [];
  let taskError: string | null = null;

  const paint = async (): Promise<void> => {
    let data: ActivityData;
    try {
      data = await call<ActivityData>("activity", { limit: 60, days: 7 });
    } catch (error) {
      root.replaceChildren(
        empty("读不到活动记录", (error as Error).message, [
          h("button", { class: "btn", type: "button", onclick: () => void paint() }, "重试"),
        ]),
      );
      return;
    }
    try {
      tasks = await loadTasks();
      taskError = null;
    } catch (error) {
      tasks = [];
      taskError = (error as Error).message;
    }
    if (disposed) return;
    ctx.setSub(`最近 7 天 · ${data.items.length + data.turn_count} 条记录 · ${tasks.length} 个定时任务`);

    const blocks: HTMLElement[] = [scheduleSection(tasks, taskError, paint)];

    if (data.items.length > 0) {
      blocks.push(
        section(
          "时间线",
          h(
            "ol",
            { class: "timeline" },
            ...data.items.map((item) => h("li", { class: `tl-item ${item.kind}` }, timelineRow(item, paint))),
          ),
        ),
      );
    }

    if (data.turns.length > 0) {
      blocks.push(
        section(
          "改过的文件",
          h("p", { class: "muted small", text: "每一轮改动都能看 diff、能撤回。撤回会把文件恢复成动手之前的样子。" }),
          h(
            "div",
            { class: "stack tight" },
            ...data.turns.map((turn) =>
              h(
                "div",
                { class: "card" },
                h(
                  "div",
                  { class: "card-head" },
                  h("h3", { text: `第 ${turn.turn} 轮 · ${turn.files} 个文件` }),
                  h("span", { class: "pill quiet", text: turn.at }),
                ),
                h("p", { class: "muted small mono", text: turn.paths.slice(0, 4).join("\n") }),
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
                          const diff = await call<{ diff: string }>("activity/diff", { turn: turn.turn });
                          openModal(`第 ${turn.turn} 轮的改动`, h("pre", { class: "detail", text: diff.diff }));
                        } catch (error) {
                          toast((error as Error).message, "bad");
                        }
                      },
                    },
                    "看 diff",
                  ),
                  h(
                    "button",
                    {
                      class: "btn",
                      type: "button",
                      onclick: async () => {
                        try {
                          const preview = await call<{ paths: string[]; count: number }>("activity/rewind", {
                            turn: turn.turn,
                          });
                          const body = h(
                            "div",
                            { class: "stack" },
                            h("p", { text: `会把下面 ${preview.count} 个文件恢复到这一轮动手之前：` }),
                            h("pre", { class: "detail", text: preview.paths.join("\n") }),
                            h(
                              "button",
                              {
                                class: "btn danger",
                                type: "button",
                                onclick: async () => {
                                  try {
                                    const result = await call<{ touched: string[]; count: number }>("activity/rewind", {
                                      turn: turn.turn,
                                      confirm: true,
                                    });
                                    toast(`已恢复 ${result.count} 个文件`);
                                    document.getElementById("modal-close")?.click();
                                    await paint();
                                  } catch (error) {
                                    toast((error as Error).message, "bad");
                                  }
                                },
                              },
                              "确认撤回",
                            ),
                          );
                          openModal("撤回这一轮", body);
                        } catch (error) {
                          toast((error as Error).message, "bad");
                        }
                      },
                    },
                    "撤回",
                  ),
                ),
              ),
            ),
          ),
        ),
      );
    }

    if (data.empty && tasks.length === 0) {
      blocks.push(
        empty("还没有活动记录", "跑一次对话或建一个定时任务，这里就会出现每一步做了什么。", [
          h("button", { class: "btn", type: "button", onclick: () => ctx.navigate("chat") }, "去说一句话"),
        ]),
      );
    }

    blocks.push(
      h("p", {
        class: "footnote",
        text: "记录来自检查点、运行日志与确认队列本身，不是另抄一份。没有证据的「完成」会如实标出来。",
      }),
    );

    root.replaceChildren(h("div", { class: "stack" }, ...blocks));
  };

  await paint();
  const timer = window.setInterval(() => {
    if (document.visibilityState === "visible") void paint();
  }, 20000);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}

function timelineRow(item: ActivityItem, repaint: () => Promise<void> | void): HTMLElement {
  const time = item.at ? clock(item.at) : item.at_local ?? "";
  return h(
    "div",
    { class: "tl-body" },
    h("div", { class: "tl-meta" }, h("span", { class: "tl-time", text: time }), h("span", { class: "pill quiet", text: KIND_LABEL[item.kind] ?? item.kind })),
    h("h3", { class: "tl-title", text: item.title }),
    item.detail ? h("p", { class: "tl-detail muted", text: item.detail }) : null,
    h(
      "div",
      { class: "tl-actions" },
      badge(item.status),
      item.evidence.length
        ? h(
            "button",
            {
              class: "link",
              type: "button",
              onclick: () =>
                openModal(
                  "证据",
                  h("div", { class: "stack" }, ...item.evidence.map((line) => h("p", { class: "mono small" }, line))),
                ),
            },
            `${item.evidence.length} 条证据`,
          )
        : null,
      item.kind === "approval" && item.status === "pending"
        ? h(
            "button",
            {
              class: "link",
              type: "button",
              onclick: async () => {
                try {
                  await call("approvals/respond", { id: item.ref, approved: true });
                  toast("已允许");
                  await repaint();
                } catch (error) {
                  toast((error as Error).message, "bad");
                }
              },
            },
            "去允许",
          )
        : null,
      h("span", { class: "muted small", text: when(item.at) }),
    ),
  );
}
