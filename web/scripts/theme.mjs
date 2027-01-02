/**
 * 把 styles.css 里「跟随系统」的深色媒体查询，展开成可被 data-theme 强制的两份覆盖层：
 *
 *   html[data-theme="dark"] …   强制深色（系统是浅色时也生效）
 *   html[data-theme="light"] …  强制浅色（锁回基础样式，覆盖系统深色媒体查询）
 *
 * 源文件仍只写一份 @media (prefers-color-scheme: dark)，构建时生成，避免两份漂移。
 * 产物不含内联脚本/样式，CSP 仍只放行 'self'。
 */

const DARK_MEDIA = /^@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)$/i;
const OPAQUE_AT = /^@(keyframes|-webkit-keyframes|font-face|import|charset|namespace|property)\b/i;

/** 顶层块拆分：返回 [{ prelude, body } | { raw }]，body 不含外层花括号。 */
function splitTopLevel(css) {
  const items = [];
  let i = 0;
  const n = css.length;
  while (i < n) {
    // 跳过空白与注释
    while (i < n) {
      if (css[i] === "/" && css[i + 1] === "*") {
        const end = css.indexOf("*/", i + 2);
        i = end === -1 ? n : end + 2;
      } else if (/\s/.test(css[i])) {
        i += 1;
      } else {
        break;
      }
    }
    if (i >= n) break;
    const start = i;
    let depth = 0;
    let quote = null;
    let sawBrace = false;
    let end = -1;
    for (; i < n; i += 1) {
      const ch = css[i];
      if (quote) {
        if (ch === "\\") i += 1;
        else if (ch === quote) quote = null;
        continue;
      }
      if (ch === "/" && css[i + 1] === "*") {
        const close = css.indexOf("*/", i + 2);
        i = close === -1 ? n : close + 1;
        continue;
      }
      if (ch === '"' || ch === "'") {
        quote = ch;
        continue;
      }
      if (ch === "{") {
        depth += 1;
        sawBrace = true;
      } else if (ch === "}") {
        depth -= 1;
        if (depth === 0 && sawBrace) {
          end = i;
          i += 1;
          break;
        }
      } else if (ch === ";" && depth === 0 && !sawBrace) {
        end = i;
        i += 1;
        break;
      }
    }
    if (end === -1) {
      items.push({ raw: css.slice(start) });
      break;
    }
    const chunk = css.slice(start, end + (sawBrace ? 1 : 0));
    if (!sawBrace) {
      items.push({ raw: chunk });
      continue;
    }
    const brace = chunk.indexOf("{");
    const prelude = chunk.slice(0, brace).trim();
    const body = chunk.slice(brace + 1, -1);
    items.push({ prelude, body });
  }
  return items;
}

function splitSelectors(text) {
  const out = [];
  let depth = 0;
  let buf = "";
  for (const ch of text) {
    if (ch === "(" || ch === "[") depth += 1;
    if (ch === ")" || ch === "]") depth -= 1;
    if (ch === "," && depth === 0) {
      out.push(buf.trim());
      buf = "";
    } else {
      buf += ch;
    }
  }
  if (buf.trim()) out.push(buf.trim());
  return out.filter(Boolean);
}

function scopeSelector(selector, prefix) {
  const sel = selector.trim();
  if (sel === ":root" || sel === "html") return prefix;
  if (sel === "body") return `${prefix} body`;
  if (/^body(?=[\s.#[:>])/.test(sel)) return `${prefix} ${sel}`;
  if (/^html(?=[\s.#[:>])/.test(sel)) return sel.replace(/^html/, prefix);
  if (/^:root(?=[\s.#[:>])/.test(sel)) return sel.replace(/^:root/, prefix);
  return `${prefix} ${sel}`;
}

function scopeRules(items, prefix) {
  const out = [];
  for (const item of items) {
    if (item.raw !== undefined) {
      if (item.raw.trim()) out.push(item.raw.trim());
      continue;
    }
    const prelude = item.prelude;
    if (DARK_MEDIA.test(prelude)) continue; // 强制主题由专用层提供，不重复
    if (prelude.startsWith("@")) {
      if (OPAQUE_AT.test(prelude)) {
        out.push(`${prelude} {${item.body}}`);
      } else {
        const inner = scopeRules(splitTopLevel(item.body), prefix);
        if (inner.length) out.push(`${prelude} {\n${inner.join("\n")}\n}`);
      }
      continue;
    }
    const selectors = splitSelectors(prelude).map((sel) => scopeSelector(sel, prefix));
    out.push(`${selectors.join(",\n")} {\n${item.body.trim()}\n}`);
  }
  return out;
}

export function expandThemeCss(source) {
  const top = splitTopLevel(source);
  const darkParts = [];
  for (const item of top) {
    if (item.raw === undefined && DARK_MEDIA.test(item.prelude)) {
      darkParts.push(...scopeRules(splitTopLevel(item.body), 'html[data-theme="dark"]'));
    }
  }
  const lightParts = scopeRules(top, 'html[data-theme="light"]');
  return [
    source.trimEnd(),
    "",
    "/* ==== 以下两层由 scripts/theme.mjs 在构建时生成，不要手改源文件之外的副本 ==== */",
    "/* 强制深色（系统为浅色时生效） */",
    ...darkParts,
    'html[data-theme="dark"] { color-scheme: dark; }',
    "/* 强制浅色（系统为深色时锁回浅色） */",
    ...lightParts,
    'html[data-theme="light"] { color-scheme: light; }',
    "",
  ].join("\n");
}
