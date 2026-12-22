import { call, type QuarantineRecord, type SoftwareItem, type SoftwarePlan } from "../api";
import { closeModal, empty, h, openModal, toast } from "../ui";
import type { AppContext } from "./today";

const SIZE_STEP = 1024;

function humanSize(value: number | undefined): string {
  let size = value ?? 0;
  if (!size) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let index = 0;
  while (size >= SIZE_STEP && index < units.length - 1) {
    size /= SIZE_STEP;
    index += 1;
  }
  return `${size >= 10 || index === 0 ? Math.round(size) : size.toFixed(1)} ${units[index]}`;
}

export async function renderSoftware(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;
  let query = "";
  let items: SoftwareItem[] = [];
  let records: QuarantineRecord[] = [];
  let loading = true;
  let error: string | null = null;

  const paint = async (): Promise<void> => {
    let data: { items: SoftwareItem[] };
    let shelf: { items: QuarantineRecord[] };
    try {
      [data, shelf] = await Promise.all([
        call<{ items: SoftwareItem[] }>("software/list", { query }),
        call<{ items: QuarantineRecord[] }>("software/quarantine", { limit: 10 }),
      ]);
      error = null;
    } catch (err) {
      error = (err as Error).message;
      data = { items: items };
      shelf = { items: records };
    }
    if (disposed) return;
    loading = false;
    items = data.items;
    records = shelf.items;
    ctx.setSub(`装着的 ${items.length} 个 · 隔离区 ${records.length} 个批次`);

    const blocks: HTMLElement[] = [];
    blocks.push(
      h(
        "div",
        { class: "notice" },
        h("strong", { text: "删除不会直接消失" }),
        h("p", {
          class: "muted",
          text:
            "勾选的目录会先搬进隔离区（同一块盘上不占双份），注册表项先导出 .reg 再删。" +
            "删错了就在下面点还原。",
        }),
      ),
    );

    const search = h("input", {
      class: "input",
      type: "search",
      placeholder: "搜一个软件，比如 Chrome / 微信 / OBS",
      value: query,
      oninput: (event: Event) => {
        query = (event.target as HTMLInputElement).value.trim();
        window.clearTimeout(timer);
        timer = window.setTimeout(() => void paint(), 220);
      },
    });
    blocks.push(h("div", { class: "toolbar" }, search));

    if (error) blocks.push(h("p", { class: "error-text", text: error }));

    if (!loading && items.length === 0) {
      blocks.push(
        empty(query ? "没有匹配的软件" : "没读到已安装软件", query ? "换个词试试。" : "这台机器可能还没装桌面应用。"),
      );
    } else {
      blocks.push(
        h(
          "div",
          { class: "stack tight" },
          ...items.slice(0, 120).map((item) => row(item)),
        ),
      );
    }

    blocks.push(quarantineSection());
    root.replaceChildren(h("div", { class: "stack" }, ...blocks));
  };

  let timer = 0;

  const row = (item: SoftwareItem): HTMLElement =>
    h(
      "article",
      { class: "card app-row" },
      h(
        "div",
        { class: "card-head" },
        h("h3", { text: item.name }),
        h("span", { class: "pill quiet", text: item.source || "未知来源" }),
      ),
      h(
        "p",
        { class: "muted small" },
        h("span", { text: item.version ? `v${item.version}` : "版本未知" }),
        h("span", { text: ` · ${humanSize(item.size)}` }),
        item.publisher ? h("span", { text: ` · ${item.publisher}` }) : null,
        item.install_location ? h("span", { class: "mono small", text: ` · ${item.install_location}` }) : null,
      ),
      h(
        "div",
        { class: "card-actions" },
        h(
          "button",
          { class: "btn small", type: "button", onclick: () => void openPlan(item) },
          "看残留",
        ),
      ),
    );

  const openPlan = async (item: SoftwareItem): Promise<void> => {
    const body = h("div", { class: "stack" }, h("p", { class: "muted", text: "正在读残留…" }));
    openModal(item.name, body);
    let plan: SoftwarePlan;
    try {
      const data = await call<{ plan: SoftwarePlan }>("software/plan", { name: item.name });
      plan = data.plan;
    } catch (err) {
      body.replaceChildren(h("p", { class: "error-text", text: (err as Error).message }));
      return;
    }
    body.replaceChildren(planForm(plan));
  };

  const planForm = (plan: SoftwarePlan): HTMLElement => {
    const selected = new Set<string>();
    const selectedReg = new Set<string>();

    const fileList = plan.files.length
      ? h(
          "div",
          { class: "stack tight" },
          ...plan.files.map((file) => {
            const box = h("input", {
              type: "checkbox",
              checked: file.safe,
              disabled: !file.safe,
              onchange: (event: Event) => {
                if ((event.target as HTMLInputElement).checked) selected.add(file.path);
                else selected.delete(file.path);
              },
            }) as HTMLInputElement;
            if (file.safe) selected.add(file.path);
            return h(
              "label",
              { class: `pick${file.safe ? "" : " blocked"}` },
              box,
              h(
                "span",
                { class: "pick-main" },
                h("span", { class: "mono small", text: file.path }),
                h("span", {
                  class: "muted small",
                  text: `${file.size_text}${file.safe ? "" : ` · 不可选：${file.reason}`}`,
                }),
              ),
            );
          }),
        )
      : h("p", { class: "muted", text: "没扫到目录残留。" });

    const regList = plan.registry.length
      ? h(
          "div",
          { class: "stack tight" },
          ...plan.registry.map((key) => {
            const box = h("input", {
              type: "checkbox",
              checked: key.allowed,
              disabled: !key.allowed,
              onchange: (event: Event) => {
                if ((event.target as HTMLInputElement).checked) selectedReg.add(key.full);
                else selectedReg.delete(key.full);
              },
            }) as HTMLInputElement;
            if (key.allowed) selectedReg.add(key.full);
            return h(
              "label",
              { class: `pick${key.allowed ? "" : " blocked"}` },
              box,
              h(
                "span",
                { class: "pick-main" },
                h("span", { class: "mono small", text: key.full }),
                h("span", {
                  class: "muted small",
                  text: key.allowed ? "删除前自动导出 .reg" : `不可选：${key.reason}`,
                }),
              ),
            );
          }),
        )
      : null;

    const confirmButton = h(
      "button",
      { class: "btn danger", type: "button" },
      "移到隔离区",
    ) as HTMLButtonElement;
    confirmButton.addEventListener("click", async () => {
      confirmButton.disabled = true;
      try {
        const result = await call<{ result: { message: string; rejected: { path: string; reason: string }[] } }>(
          "software/apply",
          {
            name: plan.name,
            files: [...selected],
            registry: [...selectedReg],
            dry_run: false,
          },
        );
        toast(result.result.message);
        const rejected = result.result.rejected ?? [];
        if (rejected.length) {
          toast(`${rejected.length} 项被拒绝：${rejected[0].reason}`, "bad");
        }
        closeModal();
        await paint();
      } catch (err) {
        toast((err as Error).message, "bad");
        confirmButton.disabled = false;
      }
    });

    const notes = plan.notes.length
      ? h(
          "div",
          { class: "stack tight" },
          ...plan.notes.map((note) => h("p", { class: "footnote", text: `· ${note}` })),
        )
      : null;

    return h(
      "div",
      { class: "stack" },
      h(
        "p",
        { class: "muted small" },
        h("span", { text: plan.version ? `v${plan.version}` : "版本未知" }),
        h("span", { text: ` · ${plan.source || "未知来源"}` }),
      ),
      plan.uninstaller.command
        ? h(
            "div",
            { class: "notice" },
            h("strong", { text: "官方卸载程序" }),
            h("p", { class: "mono small", text: plan.uninstaller.command }),
            h("p", {
              class: "muted small",
              text: "这里只清残留，不会替你按官方卸载器的按钮——那一步会弹窗、要你点。要清干净请先在系统里卸载，再回来清残留。",
            }),
          )
        : h("p", { class: "muted small", text: "没找到官方卸载程序，只能清残留。" }),
      plan.needs_elevation
        ? h("p", { class: "error-text small", text: "含系统目录或 HKLM 项：需要管理员权限，否则会被拒绝。" })
        : null,
      h("h3", { class: "sub-title", text: `可能要删的目录（${plan.files.length}）` }),
      fileList,
      regList ? h("h3", { class: "sub-title", text: `注册表项（${plan.registry.length}）` }) : null,
      regList,
      notes,
      h("div", { class: "card-actions" }, confirmButton),
    );
  };

  const quarantineSection = (): HTMLElement => {
    const head = h(
      "div",
      { class: "section-head" },
      h("h2", { class: "section-title", text: "隔离区" }),
      h("span", { class: "muted small", text: "删错了从这里搬回来" }),
    );
    if (records.length === 0) {
      return h(
        "section",
        { class: "section" },
        head,
        h("p", { class: "muted small", text: "还没有隔离过东西。第一次清理之后，这里会出现批次记录。" }),
      );
    }
    return h(
      "section",
      { class: "section" },
      head,
      h(
        "div",
        { class: "stack tight" },
        ...records.map((record) =>
          h(
            "article",
            { class: "card" },
            h(
              "div",
              { class: "card-head" },
              h("h3", { text: record.reason || record.id }),
              h("span", { class: "pill quiet", text: humanSize(record.size) }),
            ),
            h("p", { class: "muted small", text: `${record.created_text} · ${record.entries.length} 项` }),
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
                      const data = await call<{ result: { count: number; skipped: { origin: string; reason: string }[] } }>(
                        "software/restore",
                        { id: record.id },
                      );
                      toast(`已还原 ${data.result.count} 项`);
                      if (data.result.skipped.length) {
                        toast(`${data.result.skipped.length} 项没还原：${data.result.skipped[0].reason}`, "bad");
                      }
                      await paint();
                    } catch (err) {
                      toast((err as Error).message, "bad");
                      button.disabled = false;
                    }
                  },
                },
                "还原",
              ),
              h(
                "button",
                {
                  class: "btn small ghost",
                  type: "button",
                  onclick: async (event: Event) => {
                    const button = event.currentTarget as HTMLButtonElement;
                    button.disabled = true;
                    try {
                      await call("software/purge", { id: record.id });
                      toast("已彻底删除，无法恢复");
                      await paint();
                    } catch (err) {
                      toast((err as Error).message, "bad");
                      button.disabled = false;
                    }
                  },
                },
                "彻底删掉",
              ),
            ),
          ),
        ),
      ),
    );
  };

  await paint();
  return () => {
    disposed = true;
    window.clearTimeout(timer);
  };
}
