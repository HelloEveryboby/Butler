/** 歌词抽屉：同名 `.lrc` 逐行高亮，点某一行直接跳到那句。 */

import { api } from "./api";
import { el } from "./dom";
import { lyricIndexAt, parseLrc } from "./format";
import type { Player } from "./player";
import { state } from "./state";
import type { LyricLine, Track } from "./types";

export class LyricsView {
  private lines: LyricLine[] = [];
  private index = -1;

  constructor(
    private readonly panel: HTMLElement,
    private readonly body: HTMLElement,
    private readonly toggleBtn: HTMLButtonElement,
    private readonly closeBtn: HTMLButtonElement,
    private readonly player: Player,
  ) {
    this.toggleBtn.addEventListener("click", () => this.toggle());
    this.closeBtn.addEventListener("click", () => this.hide());
  }

  get visible(): boolean {
    return !this.panel.hidden;
  }

  toggle(): void {
    if (this.visible) this.hide();
    else this.show();
  }

  show(): void {
    this.panel.hidden = false;
    this.toggleBtn.classList.add("active");
    this.sync(this.player.currentTime, true);
  }

  hide(): void {
    this.panel.hidden = true;
    this.toggleBtn.classList.remove("active");
  }

  async load(track: Track | null): Promise<void> {
    this.lines = [];
    this.index = -1;
    this.body.replaceChildren();
    if (state.mode === "local" || !track || typeof track.id !== "number") return;
    try {
      const data = await api.lyrics(track.id);
      const parsed = parseLrc(data.lyrics || "");
      if (!parsed.length) {
        this.placeholder("这首没有同名 .lrc。把歌词存成同名的 .lrc 放在歌曲旁边，再重新扫描。");
        return;
      }
      this.lines = parsed;
      this.render();
      if (this.visible) this.sync(this.player.currentTime, true);
    } catch {
      this.placeholder("读不到歌词。");
    }
  }

  /** 每 4 次 timeupdate 才可能换行，这里先算再比，省掉无谓的 DOM 操作 */
  sync(time: number, force = false): void {
    if (!this.lines.length) return;
    const index = lyricIndexAt(this.lines, time);
    if (index === this.index && !force) return;
    this.index = index;
    [...this.body.children].forEach((node, i) => node.classList.toggle("on", i === index));
    const active = this.body.children[index];
    if (active && this.visible) active.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  private render(): void {
    this.body.replaceChildren();
    this.lines.forEach((line, index) => {
      const node = el("div", "lyric-line", line.text || "···");
      node.dataset.index = String(index);
      node.addEventListener("click", () => {
        this.player.seek(line.t);
        if (this.player.audio.paused) void this.player.start();
      });
      this.body.append(node);
    });
  }

  private placeholder(message: string): void {
    this.body.replaceChildren(el("div", "lyrics-empty", message));
  }
}
