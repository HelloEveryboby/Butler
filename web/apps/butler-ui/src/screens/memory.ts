import { call, type MemoryData, type MemoryItem } from "../api";
import { badge, empty, h, openModal, section, toast, when } from "../ui";
import type { AppContext } from "./today";

export async function renderMemory(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  let disposed = false;
  let query = "";

  const paint = async (): Promise<void> => {
    let data: MemoryData;
    try {
      data = await call<MemoryData>("memory/list", { query, limit: 120 });
    } catch (error) {
      root.replaceChildren(
        empty("读不到记忆", (error as Error).message, [
          h("button", { class: "btn", type: "button", onclick: () => void paint() }, "重试"),
        ]),
      );
      return;
    }
    if (disposed) return;
    ctx.setSub(`${data.stats.count} 条 · 最近写入 ${data.stats.latest ? when(data.stats.latest) : "还没有"}`);

    const blocks: HTMLElement[] = [];

    blocks.push(
      h(
        "div",
        { class: "toolbar" },
        h("input", {
          class: "input",
          type: "search",
          placeholder: "搜一下它记住了什么",
          value: query,
          oninput: (event: Event) => {
            query = (event.target as HTMLInputElement).value.trim();
            window.clearTimeout(debounce);
            debounce = window.setTimeout(() => void paint(), 250);
          },
        }),
        h(
          "button",
          {
            class: "btn",
            type: "button",
            onclick: async () => {
              try {
                const result = await call<{ markdown: string; filename: string; count: number }>("memory/export");
                download(result.filename, result.markdown);
                toast(`导出 ${result.count} 条记忆`);
              } catch (error) {
                toast((error as Error).message, "bad");
              }
            },
          },
          "导出",
        ),
      ),
    );

    if (data.items.length === 0) {
      blocks.push(
        empty(
          query ? "没有匹配的记忆" : "还没有记忆",
          query ? "换个词试试。" : "它每完成一件事才会写一条经验。跑一件小事之后回来看看。",
          query ? [] : [h("button", { class: "btn", type: "button", onclick: () => ctx.navigate("chat") }, "去说一句话")],
        ),
      );
    } else {
      blocks.push(
        section(
          "记住的事",
          ...data.items.map((item) => memoryCard(item, paint)),
        ),
      );
    }

    if (data.markdown_excerpt) {
      blocks.push(
        h(
          "details",
          { class: "section" },
          h("summary", { class: "section-title", text: "MEMORY.md 摘录" }),
          h("pre", { class: "detail", text: data.markdown_excerpt }),
          h("p", { class: "footnote", text: `文件位置：${data.memory_dir}/MEMORY.md` }),
        ),
      );
    }

    blocks.push(
      h("p", {
        class: "footnote",
        text: "删除只删结构化记录，并在 MEMORY.md 里追加一行「已删除」标记，方便回看是谁改的。",
      }),
    );

    root.replaceChildren(h("div", { class: "stack" }, ...blocks));
  };

  let debounce = 0;
  await paint();
  return () => {
    disposed = true;
    window.clearTimeout(debounce);
  };
}

function memoryCard(item: MemoryItem, repaint: () => Promise<void> | void): HTMLElement {
  return h(
    "article",
    { class: "card" },
    h(
      "div",
      { class: "card-head" },
      h("h3", { text: item.task }),
      item.status ? badge(item.status) : h("span", { class: "pill quiet", text: "经验" }),
    ),
    h("p", { class: "memory-summary", text: item.summary }),
    h(
      "div",
      { class: "card-meta muted small" },
      h("span", { text: when(item.created_at) }),
      item.tools.length ? h("span", { text: `用过：${item.tools.join("、")}` }) : null,
    ),
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          class: "link",
          type: "button",
          onclick: () => {
            const body = h(
              "div",
              { class: "stack" },
              h("p", { class: "muted", text: "删掉之后，它不会再拿这条当经验。" }),
              h("p", { class: "mono small", text: item.task }),
              h(
                "button",
                {
                  class: "btn danger",
                  type: "button",
                  onclick: async () => {
                    try {
                      await call("memory/delete", { id: item.id });
                      toast("已删除");
                      document.getElementById("modal-close")?.click();
                      await repaint();
                    } catch (error) {
                      toast((error as Error).message, "bad");
                    }
                  },
                },
                "删掉这条",
              ),
            );
            openModal("忘掉这件事", body);
          },
        },
        "删掉",
      ),
    ),
  );
}

function download(filename: string, text: string): void {
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}
