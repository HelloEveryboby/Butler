/**
 * 纯函数单测：`cd web && bun test apps/music-player`
 * 只覆盖算得出来、也不依赖浏览器的那几个——播放器的 IO 部分靠真机验收。
 */

import { describe, expect, test } from "bun:test";
import { filterTracks, fmtTime, lyricIndexAt, nextRepeat, parseLrc } from "../src/format";
import { rgbToHsl } from "../src/accent";
import type { Track } from "../src/types";

const track = (title: string, artist: string, album = ""): Track => ({
  id: 1,
  title,
  artist,
  album,
  duration: 0,
  has_cover: false,
});

describe("fmtTime", () => {
  test("常规值按 m:ss 补零", () => {
    expect(fmtTime(0)).toBe("0:00");
    expect(fmtTime(9)).toBe("0:09");
    expect(fmtTime(65)).toBe("1:05");
    expect(fmtTime(3599)).toBe("59:59");
  });

  test("非法值不吐 NaN", () => {
    expect(fmtTime(Number.NaN)).toBe("0:00");
    expect(fmtTime(-3)).toBe("0:00");
    expect(fmtTime(null)).toBe("0:00");
    expect(fmtTime(undefined)).toBe("0:00");
    expect(fmtTime(Number.POSITIVE_INFINITY)).toBe("0:00");
  });

  test("四舍五入到秒", () => {
    expect(fmtTime(1.4)).toBe("0:01");
    expect(fmtTime(1.6)).toBe("0:02");
  });
});

describe("parseLrc", () => {
  test("基本行与排序", () => {
    const lines = parseLrc("[00:12.50]第二句\n[00:01.00]第一句");
    expect(lines.map((l) => l.text)).toEqual(["第一句", "第二句"]);
    expect(lines[0].t).toBeCloseTo(1, 5);
    expect(lines[1].t).toBeCloseTo(12.5, 5);
  });

  test("一行多个时间戳会展开", () => {
    const lines = parseLrc("[00:01.00][00:05.00]副歌");
    expect(lines).toHaveLength(2);
    expect(lines[1].text).toBe("副歌");
  });

  test("offset 会整体平移", () => {
    const lines = parseLrc("[offset:500]\n[00:10.00]词");
    expect(lines[0].t).toBeCloseTo(10.5, 5);
  });

  test("没有时间戳的元信息被忽略", () => {
    expect(parseLrc("[ti:歌名]\n[ar:歌手]")).toEqual([]);
  });

  test("空文本安全", () => {
    expect(parseLrc("")).toEqual([]);
    expect(parseLrc("\n\n")).toEqual([]);
  });
});

describe("lyricIndexAt", () => {
  const lines = parseLrc("[00:01.00]a\n[00:05.00]b\n[00:09.00]c");

  test("按时间落到对应行", () => {
    expect(lyricIndexAt(lines, 0)).toBe(-1);
    expect(lyricIndexAt(lines, 1.2)).toBe(0);
    expect(lyricIndexAt(lines, 5)).toBe(1);
    expect(lyricIndexAt(lines, 100)).toBe(2);
  });

  test("提前 150ms 切行", () => {
    // 5 秒那句在 4.85 秒就切过去（提前 150ms），眼睛才不会觉得慢半拍
    expect(lyricIndexAt(lines, 4.84)).toBe(0);
    expect(lyricIndexAt(lines, 4.86)).toBe(1);
  });
});

describe("filterTracks / matchesQuery", () => {
  const items = [track("夜航", "陈婧", "潮汐"), track("Airport, 6AM", "Pale Blue", "Signal")];

  test("空查询原样返回", () => {
    expect(filterTracks(items, "   ")).toBe(items);
  });

  test("歌名、歌手、专辑都能命中，且大小写不敏感", () => {
    expect(filterTracks(items, "夜航")).toHaveLength(1);
    expect(filterTracks(items, "陈婧")).toHaveLength(1);
    expect(filterTracks(items, "潮汐")).toHaveLength(1);
    expect(filterTracks(items, "airport")).toHaveLength(1);
    expect(filterTracks(items, "signal")).toHaveLength(1);
  });

  test("以上都不沾就不返回", () => {
    expect(filterTracks(items, "不存在的歌")).toHaveLength(0);
  });
});

describe("nextRepeat", () => {
  test("off → all → one → off 闭环", () => {
    expect(nextRepeat("off")).toBe("all");
    expect(nextRepeat("all")).toBe("one");
    expect(nextRepeat("one")).toBe("off");
  });
});

describe("rgbToHsl", () => {
  test("纯红 / 纯白 / 中灰", () => {
    expect(rgbToHsl(255, 0, 0)).toEqual({ h: 0, s: 100, l: 50 });
    expect(rgbToHsl(255, 255, 255)).toEqual({ h: 0, s: 0, l: 100 });
    expect(rgbToHsl(128, 128, 128)).toEqual({ h: 0, s: 0, l: 50 });
  });

  test("纯绿与纯蓝的色相", () => {
    expect(rgbToHsl(0, 255, 0).h).toBe(120);
    expect(rgbToHsl(0, 0, 255).h).toBe(240);
  });
});
