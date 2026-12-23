/**
 * 播放核心：队列、播放/暂停、上一首下一首、进度、音量、随机与循环。
 *
 * 这里只管「放什么、放到哪」，不碰任何 DOM 外观——外观由 deck / list / lyrics 订阅事件后自己画。
 * 这样面板第七屏、桌面窗口、离线单文件版用的都是同一个脑袋，只是三件衣服。
 */

import { toast } from "./dom";
import { REPEAT_LABEL, nextRepeat } from "./format";
import type { QueueKind, RepeatMode, Track } from "./types";

export type PlayerEvent = "track" | "playing" | "time" | "volume" | "mode" | "queue";

export interface PlayerDeps {
  /** 返回可播地址：服务端 `/stream/:id`，本地文件 `blob:` */
  resolveSrc(track: Track): string | null;
  /** 服务端记一次播放（离线模式什么也不做） */
  recordPlay(track: Track): void;
  /** 切歌后重新取歌词 */
  loadLyrics(track: Track): void;
}

const VOLUME_KEY = "butler.music.volume";

export class Player {
  queue: Track[] = [];
  queueKind: QueueKind = "library";
  index = -1;
  current: Track | null = null;
  playing = false;
  shuffle = false;
  repeat: RepeatMode = "off";

  private readonly listeners = new Map<PlayerEvent, Set<() => void>>();
  private objectUrl: string | null = null;

  constructor(
    readonly audio: HTMLAudioElement,
    private readonly deps: PlayerDeps,
  ) {
    audio.addEventListener("play", () => {
      this.playing = true;
      this.emit("playing");
    });
    audio.addEventListener("pause", () => {
      this.playing = false;
      this.emit("playing");
    });
    audio.addEventListener("ended", () => this.onEnded());
    audio.addEventListener("timeupdate", () => this.emit("time"));
    audio.addEventListener("loadedmetadata", () => {
      if (this.current && Number.isFinite(audio.duration)) {
        this.current.duration = audio.duration;
      }
      this.emit("time");
    });
    audio.addEventListener("error", () => {
      if (!this.current) return;
      toast("这首播不了：系统可能不支持这个格式");
    });
    this.restoreVolume();
  }

  /* ------------------------------------------------------------- 订阅 */

  on(event: PlayerEvent, handler: () => void): void {
    let set = this.listeners.get(event);
    if (!set) {
      set = new Set();
      this.listeners.set(event, set);
    }
    set.add(handler);
  }

  private emit(event: PlayerEvent): void {
    const set = this.listeners.get(event);
    if (!set) return;
    for (const handler of set) handler();
  }

  /* ------------------------------------------------------------- 队列 */

  setQueue(items: Track[], kind: QueueKind): void {
    this.queue = items.slice();
    this.queueKind = kind;
    this.emit("queue");
  }

  playAt(index: number): void {
    const track = this.queue[index];
    if (!track) return;
    this.index = index;
    this.current = track;

    const src = this.deps.resolveSrc(track);
    this.emit("track");
    this.emit("time");
    if (!src) {
      toast("文件已不在，请重新选择");
      return;
    }
    // 上一次的临时 URL 用完就撤：连放十首不该攒十个 MB
    if (this.objectUrl && this.objectUrl !== src) {
      URL.revokeObjectURL(this.objectUrl);
      this.objectUrl = null;
    }
    if (src.startsWith("blob:")) this.objectUrl = src;

    this.audio.src = src;
    this.deps.recordPlay(track);
    this.deps.loadLyrics(track);
    void this.start();
  }

  async start(): Promise<void> {
    try {
      await this.audio.play();
    } catch (error) {
      const name = (error as DOMException | null)?.name;
      if (name === "NotAllowedError") toast("浏览器拦了自动播放，点一下播放键");
      else toast(`播不了：${(error as Error).message || "格式可能不被支持"}`);
    }
  }

  toggle(): void {
    if (!this.current) {
      if (this.queue.length) this.playAt(0);
      return;
    }
    if (this.audio.paused) void this.start();
    else this.audio.pause();
  }

  /** 自动收尾：单曲循环原地重来，列表循环/随机继续，顺序播完就停 */
  private onEnded(): void {
    if (this.repeat === "one") {
      this.audio.currentTime = 0;
      void this.start();
      return;
    }
    if (this.repeat === "off" && !this.shuffle && this.index === this.queue.length - 1) {
      this.audio.pause();
      return;
    }
    this.step(1);
  }

  step(delta: number): void {
    if (!this.queue.length) return;
    let next: number;
    if (this.shuffle) {
      if (this.queue.length === 1) next = 0;
      else {
        do {
          next = Math.floor(Math.random() * this.queue.length);
        } while (next === this.index);
      }
    } else {
      next = this.index + delta;
      if (next < 0) next = this.queue.length - 1;
      if (next >= this.queue.length) next = 0;
    }
    this.playAt(next);
  }

  next(): void {
    this.step(1);
  }

  /** 上一首：已经放了 3 秒以上就退回本首开头，这是所有播放器的肌肉记忆 */
  prev(): void {
    if (this.audio.currentTime > 3) this.audio.currentTime = 0;
    else this.step(-1);
  }

  /* ------------------------------------------------------------- 进度 */

  get duration(): number {
    if (Number.isFinite(this.audio.duration) && this.audio.duration > 0) return this.audio.duration;
    return this.current?.duration ?? 0;
  }

  get currentTime(): number {
    return this.audio.currentTime || 0;
  }

  seek(seconds: number): void {
    if (!Number.isFinite(seconds)) return;
    const limit = this.duration;
    this.audio.currentTime = Math.max(0, limit ? Math.min(seconds, limit) : seconds);
    this.emit("time");
  }

  seekRatio(ratio: number): void {
    const duration = this.duration;
    if (!duration) return;
    this.seek(Math.min(1, Math.max(0, ratio)) * duration);
  }

  /* ------------------------------------------------------------- 音量 */

  setVolume(percent: number, persist = true): void {
    const value = Math.min(1, Math.max(0, percent / 100));
    this.audio.volume = value;
    if (persist) {
      try {
        localStorage.setItem(VOLUME_KEY, String(value));
      } catch {
        /* 隐私模式忽略 */
      }
    }
    this.emit("volume");
  }

  get volumePercent(): number {
    return Math.round(this.audio.volume * 100);
  }

  toggleMute(): void {
    this.setVolume(this.audio.volume > 0 ? 0 : 80);
  }

  private restoreVolume(): void {
    try {
      const stored = Number(localStorage.getItem(VOLUME_KEY));
      this.setVolume(Number.isFinite(stored) && stored > 0 ? stored * 100 : 80, false);
    } catch {
      this.setVolume(80, false);
    }
  }

  /* ------------------------------------------------------- 随机 / 循环 */

  toggleShuffle(): void {
    this.shuffle = !this.shuffle;
    this.emit("mode");
    toast(this.shuffle ? "随机播放：开" : "随机播放：关");
  }

  cycleRepeat(): void {
    this.repeat = nextRepeat(this.repeat);
    this.emit("mode");
    toast(REPEAT_LABEL[this.repeat]);
  }
}
