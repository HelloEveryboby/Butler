/**
 * 纯函数区：不碰 DOM、不发请求。
 * 放这里的东西都能被 `bun test` 直接跑，播放器里最容易算错的就是这几个。
 */

import type { LyricLine, RepeatMode, Track } from "./types";

/** 秒 → `m:ss`；非法值给 `0:00`，避免界面上出现 NaN */
export function fmtTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "0:00";
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.round(seconds);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

/**
 * 解析 LRC。支持一行多个时间戳、`[offset:]`（毫秒）、`[mm:ss.xx]` / `[mm:ss:xx]`。
 * 返回按时间升序的列表；解析不出时间的行直接丢掉（标题/作者标签不参与滚动）。
 */
export function parseLrc(text: string): LyricLine[] {
  if (!text) return [];
  const lines: LyricLine[] = [];
  const offsetMatch = text.match(/\[offset:\s*(-?\d+)\]/i);
  const offset = offsetMatch ? Number(offsetMatch[1]) / 1000 : 0;
  for (const raw of text.split(/\r?\n/)) {
    const stamps = [...raw.matchAll(/\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]/g)];
    if (!stamps.length) continue;
    const content = raw.replace(/\[[^\]]*\]/g, "").trim();
    for (const stamp of stamps) {
      const fraction = stamp[3] ? Number(stamp[3].padEnd(3, "0")) / 1000 : 0;
      lines.push({
        t: Number(stamp[1]) * 60 + Number(stamp[2]) + fraction + offset,
        text: content,
      });
    }
  }
  return lines.filter((line) => line.t >= 0).sort((a, b) => a.t - b.t);
}

/** 当前时间落在第几句；提前 150ms 切行，人的眼睛才不会觉得慢半拍 */
export function lyricIndexAt(lines: LyricLine[], time: number, lead = 0.15): number {
  let index = -1;
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].t <= time + lead) index = i;
    else break;
  }
  return index;
}

/** 歌名 / 歌手 / 专辑 三个字段做包含匹配，大小写不敏感 */
export function matchesQuery(track: Track, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const haystack = `${track.title} ${track.artist} ${track.album}`.toLowerCase();
  return haystack.includes(q);
}

export function filterTracks(tracks: Track[], query: string): Track[] {
  const q = query.trim();
  if (!q) return tracks;
  return tracks.filter((track) => matchesQuery(track, q));
}

export function nextRepeat(mode: RepeatMode): RepeatMode {
  if (mode === "off") return "all";
  if (mode === "all") return "one";
  return "off";
}

export const REPEAT_LABEL: Record<RepeatMode, string> = {
  off: "列表播完就停",
  all: "列表循环",
  one: "单曲循环",
};

export const REPEAT_TITLE: Record<RepeatMode, string> = {
  off: "循环模式：关",
  all: "循环模式：列表",
  one: "循环模式：单曲",
};
