/**
 * 本机界面偏好——只存在这台浏览器里（localStorage），不写服务端配置。
 * 主题 / 减少动态效果 / 通知开关 / 引导是否看过 / 最后看到的版本。
 */

export type ThemePref = "system" | "light" | "dark";

export interface Prefs {
  theme: ThemePref;
  reduceMotion: boolean;
  notifyApproval: boolean;
  notifyTask: boolean;
  notifySetup: boolean;
  guided: boolean;
  seenVersion: string;
  notifReadAt: number;
  clientId: string;
}

const KEY = "butler.ui.prefs";

const DEFAULTS: Prefs = {
  theme: "system",
  reduceMotion: false,
  notifyApproval: true,
  notifyTask: true,
  notifySetup: true,
  guided: false,
  seenVersion: "",
  notifReadAt: 0,
  clientId: "",
};

let cache: Prefs | null = null;

function read(): Prefs {
  if (cache) return cache;
  const merged: Prefs = { ...DEFAULTS };
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Prefs>;
    for (const key of Object.keys(DEFAULTS) as (keyof Prefs)[]) {
      const value = raw[key];
      if (value === undefined || value === null) continue;
      if (typeof merged[key] === "boolean") {
        if (typeof value === "boolean") (merged as unknown as Record<string, unknown>)[key] = value;
      } else if (typeof merged[key] === "number") {
        if (typeof value === "number" && Number.isFinite(value)) (merged as unknown as Record<string, unknown>)[key] = value;
      } else if (typeof value === "string") {
        (merged as unknown as Record<string, unknown>)[key] = value;
      }
    }
  } catch {
    // 存储不可用或内容损坏：用默认值，不崩
  }
  if (!merged.clientId) {
    merged.clientId = `c-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`;
  }
  if (!["system", "light", "dark"].includes(merged.theme)) merged.theme = "system";
  cache = merged;
  return merged;
}

export function getPrefs(): Prefs {
  return read();
}

export function setPref<K extends keyof Prefs>(key: K, value: Prefs[K]): void {
  const prefs = read();
  prefs[key] = value;
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    // 隐私模式下写不进去也没关系，本次会话仍生效
  }
  if (key === "theme" || key === "reduceMotion") applyPrefs();
}

/** 把主题 / 减少动态效果落到 <html data-*> 上；样式表的强制主题覆盖由构建时生成。 */
export function applyPrefs(): void {
  const prefs = read();
  const root = document.documentElement;
  if (prefs.theme === "system") delete root.dataset.theme;
  else root.dataset.theme = prefs.theme;
  if (prefs.reduceMotion) root.dataset.reduceMotion = "1";
  else delete root.dataset.reduceMotion;
}
