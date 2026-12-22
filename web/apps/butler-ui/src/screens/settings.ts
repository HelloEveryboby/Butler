import { call, type LlmProvider } from "../api";
import { closeModal, h, openModal, toast } from "../ui";
import type { AppContext } from "./today";

/**
 * 在页面里把模型接上。
 *
 * 原来唯一的路径是回终端跑 `butler config` 再重启；这里写的是同一个 `.env`，
 * key 只落在本机，接口只回「已配置」，不回显完整值。
 */
export function openLlmSettings(ctx: AppContext, onSaved?: () => void | Promise<void>): void {
  const llm = ctx.bootstrap.llm;
  const providers: LlmProvider[] = llm.providers ?? [];

  const select = h("select", { class: "input", "aria-label": "选择服务商" }) as HTMLSelectElement;
  for (const provider of providers) {
    select.append(
      h("option", {
        value: provider.id,
        text: `${provider.label} · ${provider.key_env}${provider.configured ? " · 已配置" : ""}`,
      }),
    );
  }
  const current = llm.provider ?? providers[0]?.id ?? "deepseek";
  if (providers.some((provider) => provider.id === current)) select.value = current;

  const keyInput = h("input", {
    class: "input",
    type: "password",
    autocomplete: "off",
    spellcheck: "false",
    placeholder: llm.key_hint ? `已配置 ${llm.key_hint}，要换就粘新的` : "粘贴 API Key",
  }) as HTMLInputElement;

  const modelInput = h("input", {
    class: "input",
    type: "text",
    autocomplete: "off",
    placeholder: llm.model ? `当前模型：${llm.model}（留空用默认）` : "模型名（留空用该服务商默认）",
  }) as HTMLInputElement;

  const statusLine = h("p", {
    class: "muted small",
    text: llm.configured
      ? `现在用的是 ${llm.provider_label ?? llm.provider}（${llm.key_env}）`
      : "现在还没有可用的 key，发不出任务。",
  });

  const submit = h("button", { class: "btn primary", type: "button" }, "保存并立即生效") as HTMLButtonElement;
  submit.addEventListener("click", async () => {
    const key = keyInput.value.trim();
    if (!key && !llm.configured) {
      toast("先填一个 key", "bad");
      keyInput.focus();
      return;
    }
    submit.disabled = true;
    try {
      if (key) {
        await call("settings/llm/save", {
          provider: select.value,
          key,
          model: modelInput.value.trim(),
        });
        toast("已保存，现在就能发任务了");
      }
      await ctx.reloadBootstrap();
      closeModal();
      await onSaved?.();
    } catch (error) {
      toast((error as Error).message, "bad");
      submit.disabled = false;
    }
  });

  const clear = h(
    "button",
    {
      class: "btn ghost",
      type: "button",
      onclick: async () => {
        try {
          await call("settings/llm/clear", { provider: select.value });
          toast("已清掉这家 key");
          await ctx.reloadBootstrap();
          closeModal();
          await onSaved?.();
        } catch (error) {
          toast((error as Error).message, "bad");
        }
      },
    },
    "清掉这家的 key",
  );

  openModal(
    "接一个模型",
    h(
      "div",
      { class: "stack form" },
      statusLine,
      h("label", { class: "field" }, h("span", { class: "field-label", text: "服务商" }), select),
      h("label", { class: "field" }, h("span", { class: "field-label", text: "API Key" }), keyInput),
      h("label", { class: "field" }, h("span", { class: "field-label", text: "模型（可选）" }), modelInput),
      h("p", {
        class: "muted small",
        text: `Key 只写进本机 ${llm.env_file ?? ".env"}（0600），不经过任何第三方；页面上永远只显示前 4 位。`,
      }),
      h("div", { class: "card-actions" }, submit, clear),
    ),
  );
  keyInput.focus();
}
