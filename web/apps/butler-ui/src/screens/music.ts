import { getBase, getToken } from "../api";
import { h } from "../ui";
import type { AppContext } from "./today";

/**
 * 音乐：面板里的第七屏。
 *
 * 这一屏刻意不重写播放器——第七屏、桌面窗口、浏览器直接打开，加载的都是同一份
 * `/ui/music/`。两套播放器迟早会走样：一处修了歌词同步，另一处忘了。
 *
 * 这里只负责三件事：把令牌递进去、把 iframe 摆到主区域上、**切屏时别把它拆了**。
 *
 * 为什么不放在 `#view` 里：`#view` 每次切屏都被 `replaceChildren` 清空，iframe 被移出
 * 文档就丢了 browsing context，音乐立刻断。所以 iframe 挂在 body 上的固定舞台里，
 * 尺寸跟着 `#view` 的 rect 同步；切屏只是把舞台藏起来，播放器照旧在放。
 */

const UI_FALLBACK = "/ui/music/";

let stage: HTMLDivElement | null = null;
let frame: HTMLIFrameElement | null = null;
let watching = false;

/** 舞台：body 级、fixed 定位，永远不挪 iframe 的父节点，所以永远不会重载 */
function ensureStage(): { stage: HTMLDivElement; frame: HTMLIFrameElement } {
  if (!stage) {
    stage = h("div", { id: "music-stage" }) as HTMLDivElement;
    stage.style.display = "none";
    document.body.append(stage);
  }
  if (!frame) {
    frame = h("iframe", {
      class: "music-frame",
      title: "Butler 音乐",
      allow: "autoplay",
    }) as HTMLIFrameElement;
    stage.append(frame);
  }
  watchResize();
  return { stage, frame };
}

/** 舞台跟着 #view 的位置走：侧栏收起、窗口缩放、手机翻屏都要跟得上 */
function syncStage(): void {
  if (!stage) return;
  const view = document.getElementById("view");
  if (!view) return;
  const rect = view.getBoundingClientRect();
  stage.style.top = `${Math.round(rect.top)}px`;
  stage.style.left = `${Math.round(rect.left)}px`;
  stage.style.width = `${Math.round(rect.width)}px`;
  stage.style.height = `${Math.round(rect.height)}px`;
}

function watchResize(): void {
  if (watching) return;
  watching = true;
  window.addEventListener("resize", syncStage);
  const view = document.getElementById("view");
  if (view && "ResizeObserver" in window) {
    new ResizeObserver(() => syncStage()).observe(view);
  }
}

/**
 * 播放器地址：路径由后端给（`status.ui_path`），前端只负责补令牌。
 * 两边各拼一份 URL 的话，改挂载点就会漏一处。
 */
export async function resolveUiUrl(): Promise<string> {
  const base = getBase();
  let path = UI_FALLBACK;
  try {
    const res = await fetch(`${base}/api/music/status?token=${encodeURIComponent(getToken())}`, {
      headers: { Accept: "application/json" },
    });
    if (res.ok) {
      const data = (await res.json()) as { status?: { ui_path?: string } };
      if (data.status?.ui_path) path = data.status.ui_path;
    }
  } catch {
    /* 网关没起就用默认路径：iframe 里会显示连不上的提示，不至于整屏空白 */
  }
  return `${base}${path}#t=${encodeURIComponent(getToken())}`;
}

export async function renderMusic(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  ctx.setSub("本地曲库 · mp3 / flac / m4a / wav · 切到别的屏也不会停");

  const { stage: box, frame: player } = ensureStage();
  box.style.display = "block";
  syncStage();

  if (!player.src) {
    player.src = await resolveUiUrl();
  }

  // 占位：撑住滚动高度，并让 `.view:has(.music-section)` 继续放开宽度
  const section = h("section", { class: "section music-section" });
  section.append(h("div", { class: "music-slot", "aria-hidden": "true" }));
  root.append(section);

  return () => {
    // 只藏不拆：iframe 一旦离开文档，播放就没了
    if (box) box.style.display = "none";
  };
}


/**
 * 单屏总览里的音乐卡片：iframe 直接嵌在卡片内部（不是 body 级固定舞台）。
 * 播放器本身仍是同一份 `/ui/music/`，只是宿主从整屏舞台换成了卡片槽位。
 */
export async function renderMusicCard(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  ctx.setSub("本地曲库 · mp3 / flac / m4a / wav");
  const slot = h("div", { class: "music-inline" });
  const frame = h("iframe", {
    class: "music-frame inline",
    title: "Butler 音乐",
    allow: "autoplay",
  }) as HTMLIFrameElement;
  slot.append(frame);
  root.replaceChildren(slot);
  try {
    frame.src = await resolveUiUrl();
  } catch {
    frame.src = `${getBase()}${UI_FALLBACK}`;
  }
  return () => {
    /* 卡片卸载时浏览器会一起收走 iframe，不需要手动清理 */
  };
}
