/**
 * 左侧「唱机」：封面、曲名、进度条、五个控制键、音量与歌词开关。
 * 全部只读 Player 的状态，改动一律回调给 Player——界面不自己记播放状态，避免两处真相。
 */

import type { CoverArt } from "./accent";
import { $ } from "./dom";
import { REPEAT_TITLE, fmtTime } from "./format";
import type { Player } from "./player";
import type { Track } from "./types";

export interface DeckDeps {
  /** 有封面就返回 `/api/music/cover/:id`，没有返回 null */
  coverUrl(track: Track): string | null;
}

export class Deck {
  private readonly root: HTMLElement;
  private readonly title = $("now-title");
  private readonly meta = $("now-meta");
  private readonly current = $("t-cur");
  private readonly total = $("t-all");
  private readonly track = $("track");
  private readonly fill = $("track-fill");
  private readonly playBtn = $<HTMLButtonElement>("btn-play");
  private readonly repeatBtn = $<HTMLButtonElement>("btn-repeat");
  private readonly shuffleBtn = $<HTMLButtonElement>("btn-shuffle");
  private readonly muteBtn = $<HTMLButtonElement>("btn-mute");
  private readonly volume = $<HTMLInputElement>("vol");
  private dragging = false;

  constructor(
    private readonly player: Player,
    private readonly art: CoverArt,
    private readonly deps: DeckDeps,
  ) {
    const root = document.querySelector(".deck");
    if (!root) throw new Error("页面缺少 .deck");
    this.root = root as HTMLElement;

    this.playBtn.addEventListener("click", () => this.player.toggle());
    $("btn-next").addEventListener("click", () => this.player.next());
    $("btn-prev").addEventListener("click", () => this.player.prev());
    this.shuffleBtn.addEventListener("click", () => this.player.toggleShuffle());
    this.repeatBtn.addEventListener("click", () => this.player.cycleRepeat());
    this.muteBtn.addEventListener("click", () => this.player.toggleMute());
    this.volume.addEventListener("input", () => {
      this.player.setVolume(Number(this.volume.value));
    });

    this.track.addEventListener("pointerdown", (event) => {
      if (!this.player.current) return;
      this.dragging = true;
      this.track.classList.add("dragging");
      this.track.setPointerCapture(event.pointerId);
      this.seekFrom(event);
    });
    this.track.addEventListener("pointermove", (event) => {
      if (this.dragging) this.seekFrom(event);
    });
    const stop = (event: PointerEvent) => {
      this.dragging = false;
      this.track.classList.remove("dragging");
      try {
        this.track.releasePointerCapture(event.pointerId);
      } catch {
        /* 已经释放 */
      }
    };
    this.track.addEventListener("pointerup", stop);
    this.track.addEventListener("pointercancel", stop);
  }

  private seekFrom(event: PointerEvent): void {
    const rect = this.track.getBoundingClientRect();
    const x = Math.min(Math.max(event.clientX - rect.left, 0), rect.width);
    this.player.seekRatio(rect.width ? x / rect.width : 0);
    this.paintTime();
  }

  paintTrack(): void {
    const track = this.player.current;
    if (!track) return;
    this.title.textContent = track.title || "未命名";
    const parts = [track.artist || "未知艺术家"];
    if (track.album) parts.push(`《${track.album}》`);
    if (track.year) parts.push(String(track.year));
    this.meta.textContent = parts.join(" · ");
    this.total.textContent = fmtTime(track.duration);
    this.art.render(this.deps.coverUrl(track), track.id, track);
  }

  /** 没有选中曲目时的待机文案（曲库空 / 连不上 / 离线未选文件，文案由 main 决定） */
  paintIdle(title: string, meta: string): void {
    this.title.textContent = title;
    this.meta.textContent = meta;
    this.total.textContent = "0:00";
  }

  paintPlaying(): void {
    const playing = this.player.playing && !!this.player.current;
    this.root.classList.toggle("playing", playing);
    this.playBtn.textContent = playing ? "❚❚" : "▶";
    this.playBtn.classList.toggle("playing", playing);
    this.playBtn.title = playing ? "暂停" : "播放";
  }

  paintTime(): void {
    const duration = this.player.duration;
    const ratio = duration ? Math.min(1, this.player.currentTime / duration) : 0;
    this.fill.style.width = `${ratio * 100}%`;
    this.current.textContent = fmtTime(this.player.currentTime);
    if (duration) this.total.textContent = fmtTime(duration);
  }

  paintVolume(): void {
    const percent = this.player.volumePercent;
    this.volume.value = String(percent);
    this.muteBtn.classList.toggle("active", percent === 0);
  }

  paintMode(): void {
    this.shuffleBtn.classList.toggle("active", this.player.shuffle);
    this.shuffleBtn.title = this.player.shuffle ? "随机播放：开" : "随机播放：关";
    const mode = this.player.repeat;
    this.repeatBtn.classList.toggle("active", mode !== "off");
    this.repeatBtn.textContent = mode === "one" ? "⟳¹" : "⟳";
    this.repeatBtn.title = REPEAT_TITLE[mode];
  }
}
