/* ══════════════════════════════════════════════════════════════
   api.js —— 唯一“后端”入口。当前全部返回 mock，但签名 / 延迟 /
   错误分支与真实接口一致；接后端时只替换函数体，页面不用改。
   每个函数头注释标注了目标 HTTP 契约。
   ══════════════════════════════════════════════════════════════ */

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const API = {
  /* GET /api/skills?q=&cat= → { code: 0, data: Skill[] } */
  async listSkills({ q = "", cat = "全部" } = {}) {
    await delay(320);
    const kw = q.trim().toLowerCase();
    return {
      code: 0,
      data: window.DB.skills.filter((s) => {
        const byCat = cat === "全部" || s.cat === cat;
        const byKw =
          !kw ||
          s.name.toLowerCase().includes(kw) ||
          s.id.toLowerCase().includes(kw) ||
          s.desc.toLowerCase().includes(kw);
        return byCat && byKw;
      }),
    };
  },

  /* GET /api/skills/:id → { code: 0, data: Skill } | { code: 404 } */
  async getSkill(id) {
    await delay(280);
    const skill = window.DB.skills.find((s) => s.id === id);
    if (!skill) return { code: 404, message: "技能不存在" };
    // TODO: replace with fetch(`/api/skills/${id}`)
    return { code: 0, data: skill };
  },

  /* POST /api/chat/messages { text } → { code: 0, data: Message } */
  async sendMessage({ text }) {
    await delay(760);
    const reply = cannedReply(text);
    // TODO: replace with a real streaming model call; keep the message shape
    return { code: 0, data: { from: "ai", text: reply, time: nowHM() } };
  },

  /* PATCH /api/todos/:id { done } → { code: 0 } */
  async toggleTodo(id, done) {
    await delay(180);
    const todo = window.DB.todos.find((t) => t.id === id);
    if (todo) todo.done = done;
    // TODO: replace with fetch(`/api/todos/${id}`, { method: "PATCH" })
    return { code: 0, data: todo };
  },

  /* PATCH /api/crons/:id { on } → { code: 0 } */
  async toggleCron(id, on) {
    await delay(220);
    const cron = window.DB.crons.find((c) => c.id === id);
    if (cron) {
      cron.on = on;
      cron.next = on ? "按计划等待下次触发" : "已关闭";
    }
    // TODO: replace with fetch(`/api/crons/${id}`, { method: "PATCH" })
    return { code: 0, data: cron };
  },

  /* POST /api/approvals/:id { decision: "approve" | "reject" } → { code: 0 } */
  async resolveApproval(id, decision) {
    await delay(420);
    window.DB.approvals = window.DB.approvals.filter((a) => a.id !== id);
    // TODO: replace with fetch(`/api/approvals/${id}`, { method: "POST" })
    return { code: 0, data: { id, decision } };
  },

  /* GET /api/usage?range=month → { code: 0, data: Usage } */
  async getUsage() {
    await delay(300);
    return { code: 0, data: window.DB.usage };
  },

  /* GET /api/notices → { code: 0, data: Notice[] } */
  async getNotices() {
    await delay(240);
    return { code: 0, data: window.DB.notices };
  },

  /* PUT /api/settings { patch } → { code: 0 } */
  async saveSettings(patch) {
    await delay(200);
    const saved = { ...readSettings(), ...patch };
    localStorage.setItem("butler.mobile.settings", JSON.stringify(saved));
    // TODO: replace with fetch("/api/settings", { method: "PUT" })
    return { code: 0, data: saved };
  },

  /* ══════════ 初始化 / 安装配置链路 ══════════ */

  /* GET /api/setup/checks → { code: 0, data: Check[] } */
  async runChecks() {
    await delay(1200);
    // TODO: replace with GET /api/setup/checks（真实环境探测）
    return { code: 0, data: window.DB.checks.map((c) => ({ ...c })) };
  },

  /* POST /api/setup/checks/:id/fix → { code: 0, data: Check } */
  async fixCheck(id) {
    await delay(900);
    const check = window.DB.checks.find((c) => c.id === id);
    if (check) {
      check.state = "ok";
      check.detail = "127.0.0.1:8787 · 已启动并监听";
      check.action = "";
    }
    // TODO: replace with POST /api/setup/checks/:id/fix
    return { code: 0, data: check };
  },

  /* GET /api/setup/queue?plan=standard → { code: 0, data: QueueItem[] } */
  async getQueue(plan) {
    await delay(300);
    const base = window.DB.queue;
    const data = plan === "lite" ? base.slice(0, 4) : plan === "full" ? base : base.slice(0, 5);
    // TODO: replace with GET /api/setup/queue?plan=
    return { code: 0, data: data.map((item) => ({ ...item })) };
  },

  /* POST /api/setup/install { plan, name } → { code: 0, data: { name, ms } } */
  async installComponent({ name }) {
    await delay(520 + Math.round(Math.random() * 620));
    // TODO: replace with a real SSE/WebSocket progress channel
    return { code: 0, data: { name } };
  },

  /* POST /api/setup/config/validate { provider, key } → { code: 0, data: { ok, message } } */
  async validateKey({ provider, key }) {
    await delay(650);
    const ok = provider === "local" || key.trim().length >= 8;
    // TODO: replace with POST /api/setup/config/validate
    return {
      code: 0,
      data: {
        ok,
        message: ok ? "密钥格式正确，连通性测试通过" : "密钥至少 8 位，且需以 sk- 开头",
      },
    };
  },

  /* POST /api/setup/finish { config } → { code: 0 } */
  async finishSetup(config) {
    await delay(800);
    localStorage.setItem("butler.mobile.setup", JSON.stringify({ done: true, ...config }));
    // TODO: replace with POST /api/setup/finish（写入 config.yaml 与服务注册）
    return { code: 0, data: { done: true } };
  },

  /* GET /api/env → { code: 0, data: Env } */
  async getEnv() {
    await delay(280);
    return { code: 0, data: window.DB.env };
  },
};

function readSettings() {
  try {
    return JSON.parse(localStorage.getItem("butler.mobile.settings") || "{}");
  } catch {
    return {};
  }
}

function nowHM() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/* 演示用固定回复：按关键词覆盖“未来版本”的典型场景，不调用任何模型 */
function cannedReply(text) {
  const t = text || "";
  if (/日程|冲突|风险/.test(t)) {
    return "今天有两处风险：11:00 牙科复查之后只有 90 分钟回程，14:00 的验收会可能赶不上；另外 9:30 的评审还没确认会议室。要我把 14:00 顺延到 14:30 吗？";
  }
  if (/预算|花了|账单/.test(t)) {
    return "本月已用 ¥42.8，预算 ¥80，还剩 46%。增速主要来自记忆整理（占 token 的 24%）。";
  }
  if (/周报|纪要|总结/.test(t)) {
    return "我把这周的 6 条活动和 3 个结论整理成了一版草稿，存在「文档共创」里。发送前会先给你过一遍。";
  }
  return "收到。这类操作我会先做一步、把结果给你看，再问要不要继续。原型里固定返回这句演示文本，真实模型在 v2 接入。";
}

window.API = API;
window.readSettings = readSettings;
window.delay = delay;
