import { getBase, getToken } from "../api";
import { h } from "../ui";
import type { AppContext } from "./today";

/**
 * 音乐：面板里的第七屏。
 *
 * 这一屏故意不重写播放器——第七屏和桌面窗口加载的是同一份 `/ui/music/`。
 * 两套播放器迟早会走样：一处修了歌词同步，另一处忘了。
 * 这里只负责「把令牌递进去」和「给 iframe 一个能撑满的高度」。
 */
export async function renderMusic(root: HTMLElement, ctx: AppContext): Promise<() => void> {
  ctx.setSub("本地曲库 · mp3 / flac / m4a / wav");

  const base = getBase();
  const token = getToken();
  // 令牌走 URL 片段（#t=）：片段不会进服务端日志，player 自己接管后立刻从地址栏抹掉
  const src = `${base}/ui/music/#t=${encodeURIComponent(token)}`;

  const frame = h("iframe", {
    class: "music-frame",
    src,
    title: "Butler 音乐",
    allow: "autoplay",
  }) as HTMLIFrameElement;

  const hint = h(
    "p",
    { class: "muted small" },
    "播放器读的是 Butler 的本地曲库，只建索引，不改动你的文件。想单独开一个窗口用 butler music。",
  );

  root.append(h("section", { class: "section music-section" }, frame, hint));

  return () => {
    frame.src = "about:blank";
    frame.remove();
  };
}
