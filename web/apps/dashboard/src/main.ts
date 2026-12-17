/**
 * 定时任务控制台。
 *
 * 只做三件事：看清有哪些计划、每次跑成什么样、就地触发或暂停。
 * 所有数据来自 /api/features/schedule/*，字段与 Python 侧同一份契约
 * （web/contract.json → generated.ts）。
 */
import {
  ButlerApiError,
  createButlerClient,
  type CreateTaskInput,
  type RunRecord,
  type ScheduleMeta,
  type ScheduleTask,
} from "../../../packages/butler-client/src/index";

const POLL_MS = 5000;
const WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const STATUS_TEXT: Record<string, string> = {
  running: "运行中",
  done: "已完成",
  failed: "失败",
  timeout: "超时",
  deferred: "延后",
};
const MODE_TEXT: Record<string, string> = {
  continue: "继续会话",
  new: "每次新会话",
  standalone: "独立任务",
};

function $<T extends HTMLElement>(id: string): T {
  const node = document.getElementById(id);
  if (!node) throw new Error(`缺少节点 #${id}`);
  return node as T;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function badge(status: string | null, enabled: boolean): HTMLElement {
  if (!enabled) return el("span", "badge paused", "已暂停");
  const key = status ?? "idle";
  return el("span", `badge ${key}`, STATUS_TEXT[key] ?? "尚未运行");
}

const state: {
  meta: ScheduleMeta | null;
  tasks: ScheduleTask[];
  selected: string | null;
  selectedRuns: RunRecord[];
} = { meta: null, tasks: [], selected: null, selectedRuns: [] };

const tokenInput = $<HTMLInputElement>("token");
const serverHint = $("server-hint");
const taskBody = $<HTMLTableSectionElement>("task-body");
const emptyHint = $("empty");
const countLabel = $("count");
const detailTitle = $("detail-title");
const detailSub = $("detail-sub");
const detailBody = $("detail-body");
const toast = $("toast");
const llmWarning = $("llm-warning");
const form = $<HTMLFormElement>("create-form");
const kindSelect = $<HTMLSelectElement>("f-kind");
const modeSelect = $<HTMLSelectElement>("f-mode");
const notifySelect = $<HTMLSelectElement>("f-notify");

function baseUrl(): string {
  const fromQuery = new URLSearchParams(location.search).get("api");
  return fromQuery ? fromQuery.replace(/\/+$/, "") : "";
}

let client = createButlerClient({ baseUrl: baseUrl(), token: tokenInput.value.trim() });

let toastTimer = 0;

function showToast(message: string, kind: "good" | "bad" = "good"): void {
  toast.textContent = message;
  toast.className = `toast ${kind}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toast.className = "toast hidden";
  }, 4000);
}

function errorText(error: unknown): string {
  if (error instanceof ButlerApiError) return `${error.message}${error.code ? `（${error.code}）` : ""}`;
  if (error instanceof Error) return error.message;
  return String(error);
}

function fmtDelta(ts: number | null): string {
  if (!ts) return "";
  const diff = Date.now() / 1000 - ts;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return `${Math.floor(diff / 86400)} 天前`;
}

// --------------------------------------------------------------------------- //
// 列表
// --------------------------------------------------------------------------- //

function renderTasks(): void {
  taskBody.replaceChildren();
  countLabel.textContent = state.tasks.length ? `${state.tasks.length} 个` : "";
  emptyHint.classList.toggle("hidden", state.tasks.length > 0);

  for (const task of state.tasks) {
    const row = el("tr");
    if (task.id === state.selected) row.className = "selected";

    const nameCell = el("td");
    nameCell.append(el("div", "name", task.name));
    nameCell.append(
      el(
        "div",
        "sub",
        `${MODE_TEXT[task.mode] ?? task.mode}${task.deleted ? " · 已删除" : ""}` +
          (task.missed_count ? ` · 补跑 ${task.missed_count} 次` : "") +
          (task.deferrals ? ` · 延后 ${task.deferrals} 次` : ""),
      ),
    );

    const planCell = el("td", "sub", task.plan);
    const nextCell = el("td", "sub", task.next_run_local ?? "—");
    const lastCell = el("td", "sub", task.last_run_local ?? "—");
    const statusCell = el("td");
    statusCell.append(badge(task.last_status, task.enabled && !task.deleted));

    const actionCell = el("td", "right");
    const runBtn = el("button", "btn", "立即执行");
    runBtn.type = "button";
    runBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      void runNow(task);
    });

    const toggleBtn = el("button", "btn", task.enabled ? "暂停" : "恢复");
    toggleBtn.type = "button";
    toggleBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      void toggleTask(task);
    });

    const deleteBtn = el("button", "btn danger", "删除");
    deleteBtn.type = "button";
    deleteBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      void deleteTask(task);
    });

    actionCell.append(runBtn, toggleBtn, deleteBtn);
    row.append(nameCell, planCell, nextCell, lastCell, statusCell, actionCell);
    row.addEventListener("click", () => void selectTask(task.id));
    taskBody.append(row);
  }
}

async function refreshTasks(): Promise<void> {
  try {
    const data = await client.listTasks();
    state.tasks = data.tasks;
    serverHint.textContent = `已连接 · ${new Date().toLocaleTimeString()}`;
    renderTasks();
  } catch (error) {
    serverHint.textContent = "连接失败";
    showToast(`读取任务失败：${errorText(error)}`, "bad");
  }
}

// --------------------------------------------------------------------------- //
// 详情
// --------------------------------------------------------------------------- //

function renderDetail(task: ScheduleTask, runs: RunRecord[]): void {
  detailTitle.textContent = task.name;
  detailSub.textContent = `${task.plan}｜${MODE_TEXT[task.mode] ?? task.mode}`;
  detailBody.className = "";
  detailBody.replaceChildren();

  const prompt = el("div", "block");
  prompt.append(el("div", "label", "任务指令"));
  prompt.append(el("pre", "", task.prompt || "（空）"));

  const facts = el("div", "block");
  facts.append(el("div", "label", "配置"));
  const lines = [
    `下次：${task.next_run_local ?? "—"}　上次：${task.last_run_local ?? "—"}`,
    `时区：${task.timezone}　通知：${task.notify_policy} / ${task.notify_channel}`,
    `模式：${MODE_TEXT[task.mode] ?? task.mode}${task.session_id ? `（${task.session_id}）` : ""}`,
    task.last_error ? `最近错误：${task.last_error.split("\n")[0]}` : "",
  ].filter(Boolean);
  facts.append(el("pre", "", lines.join("\n")));

  const runsBox = el("div", "block");
  runsBox.append(el("div", "label", `最近运行（${runs.length}）`));
  const list = el("div", "runs");
  if (!runs.length) {
    list.append(el("p", "muted small", "还没有运行记录。没有记录不代表成功。"));
  }
  for (const run of runs) {
    const card = el("div", "run");
    const head = el("div", "run-head");
    head.append(badge(run.status, true));
    head.append(
      el(
        "span",
        "run-meta",
        `${run.started_local ?? ""} · ${((run.duration_ms ?? 0) / 1000).toFixed(1)}s · ${run.trigger}` +
          (run.missed ? ` · 补跑前错过 ${run.missed} 次` : ""),
      ),
    );
    card.append(head);
    if (run.error) card.append(el("div", "run-output", run.error.split("\n")[0]));
    if (run.output) {
      card.append(
        el("div", "run-output", run.output.trim() + (run.output_truncated ? "…" : "")),
      );
    }
    if (run.session_id) card.append(el("div", "run-meta", `会话：${run.session_id}`));
    list.append(card);
  }
  runsBox.append(list);

  detailBody.append(prompt, facts, runsBox);
}

async function selectTask(taskId: string): Promise<void> {
  state.selected = taskId;
  renderTasks();
  try {
    const data = await client.getTask(taskId);
    state.selectedRuns = data.runs;
    renderDetail(data.task, data.runs);
  } catch (error) {
    showToast(`读取详情失败：${errorText(error)}`, "bad");
  }
}

// --------------------------------------------------------------------------- //
// 操作
// --------------------------------------------------------------------------- //

async function runNow(task: ScheduleTask): Promise<void> {
  const ok = window.confirm(
    `立即执行「${task.name}」？\n这会真实执行一次，与自动触发产生同样的副作用。`,
  );
  if (!ok) return;
  try {
    const data = await client.runNow(task.id);
    const status = data.run?.status ?? "unknown";
    showToast(`「${task.name}」执行结束：${STATUS_TEXT[status] ?? status}`, "good");
    await refreshTasks();
    if (state.selected === task.id) await selectTask(task.id);
  } catch (error) {
    showToast(`执行失败：${errorText(error)}`, "bad");
  }
}

async function toggleTask(task: ScheduleTask): Promise<void> {
  try {
    await client.control(task.id, task.enabled ? "pause" : "resume");
    showToast(`已${task.enabled ? "暂停" : "恢复"}「${task.name}」`, "good");
    await refreshTasks();
  } catch (error) {
    showToast(`操作失败：${errorText(error)}`, "bad");
  }
}

async function deleteTask(task: ScheduleTask): Promise<void> {
  const ok = window.confirm(
    `删除「${task.name}」的计划？\n后续不再执行，已有运行记录与聊天卡片保留。`,
  );
  if (!ok) return;
  try {
    await client.control(task.id, "delete");
    showToast(`已删除「${task.name}」`, "good");
    if (state.selected === task.id) {
      state.selected = null;
      detailTitle.textContent = "详情与运行记录";
      detailSub.textContent = "";
      detailBody.className = "muted";
      detailBody.textContent = "选一个任务看指令和每次运行的结果。";
    }
    await refreshTasks();
  } catch (error) {
    showToast(`删除失败：${errorText(error)}`, "bad");
  }
}

// --------------------------------------------------------------------------- //
// 新建表单
// --------------------------------------------------------------------------- //

function fillSelect(select: HTMLSelectElement, choices: Array<{ value: string; label: string }>): void {
  select.replaceChildren();
  for (const choice of choices) {
    const option = el("option", "", choice.label);
    option.value = choice.value;
    select.append(option);
  }
}

function buildWeekdayChips(): void {
  const box = $("f-weekdays");
  box.replaceChildren();
  WEEKDAY_LABELS.forEach((label, index) => {
    const chip = el("label", "chip");
    const input = el("input");
    input.type = "checkbox";
    input.value = String(index);
    input.addEventListener("change", () => {
      chip.classList.toggle("on", input.checked);
    });
    chip.append(input, el("span", "", label));
    box.append(chip);
  });
}

function syncFormRows(): void {
  const kind = kindSelect.value;
  const needs = state.meta?.kinds.find((item) => item.value === kind)?.needs ?? ["at"];
  for (const node of Array.from(document.querySelectorAll<HTMLElement>("[data-needs]"))) {
    const names = (node.dataset.needs ?? "").split(",").filter(Boolean);
    const isKindRow = names.some((name) => ["at", "minutes", "hours", "weekdays", "day", "expr"].includes(name));
    if (isKindRow) {
      node.classList.toggle("hidden", !names.some((name) => needs.includes(name)));
    } else if (names.includes("session_id")) {
      node.classList.toggle("hidden", modeSelect.value !== "continue");
    }
  }
}

function buildCreateInput(): CreateTaskInput {
  const kind = kindSelect.value;
  const input: CreateTaskInput = {
    name: $<HTMLInputElement>("f-name").value.trim(),
    prompt: $<HTMLTextAreaElement>("f-prompt").value.trim(),
    kind,
    timezone: $<HTMLInputElement>("f-timezone").value.trim() || "Asia/Shanghai",
    mode: modeSelect.value,
    notify_policy: notifySelect.value,
  };
  if (kind === "once" || kind === "daily" || kind === "weekdays" || kind === "weekly" || kind === "monthly") {
    input.at = $<HTMLInputElement>("f-at").value.trim();
  }
  if (kind === "every_minutes") input.minutes = Number($<HTMLInputElement>("f-minutes").value);
  if (kind === "every_hours") input.hours = Number($<HTMLInputElement>("f-hours").value);
  if (kind === "monthly") input.day = Number($<HTMLInputElement>("f-day").value);
  if (kind === "cron") input.expr = $<HTMLInputElement>("f-expr").value.trim();
  if (kind === "weekly") {
    input.weekdays = Array.from(
      document.querySelectorAll<HTMLInputElement>("#f-weekdays input:checked"),
    ).map((node) => Number(node.value));
  }
  const session = $<HTMLInputElement>("f-session").value.trim();
  if (session) input.session_id = session;
  return input;
}

async function submitCreate(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  const input = buildCreateInput();
  if (!input.name || !input.prompt) {
    showToast("名称和任务指令都要填", "bad");
    return;
  }
  try {
    const data = await client.createTask(input);
    showToast(`已创建「${data.task.name}」，下次 ${data.task.next_run_local ?? "—"}`, "good");
    form.reset();
    $<HTMLInputElement>("f-timezone").value = "Asia/Shanghai";
    syncFormRows();
    await refreshTasks();
    await selectTask(data.task.id);
  } catch (error) {
    showToast(`创建失败：${errorText(error)}`, "bad");
  }
}

// --------------------------------------------------------------------------- //
// 启动
// --------------------------------------------------------------------------- //

async function boot(): Promise<void> {
  tokenInput.value = localStorage.getItem("butler.token") ?? "";
  client = createButlerClient({ baseUrl: baseUrl(), token: tokenInput.value.trim() });

  try {
    state.meta = await client.meta();
    fillSelect(kindSelect, state.meta.kinds);
    fillSelect(modeSelect, state.meta.modes);
    fillSelect(notifySelect, state.meta.notify_policies);
    const executor = state.meta.executor;
    const degraded = executor.mode !== "agent" || !executor.llm_ready;
    llmWarning.classList.toggle("hidden", !degraded);
    if (executor.mode !== "agent") {
      llmWarning.textContent =
        "当前执行器只发事件（agent.schedule_executor=event），「立即执行」不会真的调用模型。";
    }
    // 默认"每次新会话"：与 Python 侧"continue 没给 session_id 会退回 new"保持一致，
    // 避免表单上写着"继续已有会话"、实际却新建了一个会话。
    modeSelect.value = "new";
  } catch (error) {
    showToast(`读取表单枚举失败：${errorText(error)}`, "bad");
  }

  buildWeekdayChips();
  kindSelect.addEventListener("change", syncFormRows);
  modeSelect.addEventListener("change", syncFormRows);
  syncFormRows();

  form.addEventListener("submit", (event) => void submitCreate(event));
  $("refresh").addEventListener("click", () => void refreshTasks());

  tokenInput.addEventListener("change", () => {
    const value = tokenInput.value.trim();
    if (value) localStorage.setItem("butler.token", value);
    else localStorage.removeItem("butler.token");
    client = createButlerClient({ baseUrl: baseUrl(), token: value });
    void refreshTasks();
  });

  await refreshTasks();

  window.setInterval(() => {
    const auto = $<HTMLInputElement>("auto").checked;
    if (!auto || document.hidden) return;
    void refreshTasks();
    if (state.selected) void selectTask(state.selected);
  }, POLL_MS);

  if (state.tasks.length) await selectTask(state.tasks[0].id);
}

void boot();
