/**
 * 封面与主色。
 *
 * 主色不是随手挑的：从封面缩略图上加权取平均——越有颜色、越不极端的像素权重越高，
 * 纯黑纯白会把颜色冲淡。取不到（没有封面 / 读不了画布）就用歌名哈希出一支颜色，
 * 至少每首歌有自己的一套，不会整页一个死色。
 */

import type { Track, TrackId } from "./types";

export interface Hsl {
  h: number;
  s: number;
  l: number;
}

export function rgbToHsl(r: number, g: number, b: number): Hsl {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) / 6;
    else if (max === gn) h = ((bn - rn) / d + 2) / 6;
    else h = ((rn - gn) / d + 4) / 6;
  }
  return { h: Math.round(h * 360), s: Math.round(s * 100), l: Math.round(l * 100) };
}

export class CoverArt {
  private readonly cache = new Map<string, Hsl>();
  /** 快速切歌时，上一张的 onload 不能把这一张的颜色盖掉 */
  private seq = 0;

  constructor(
    private readonly img: HTMLImageElement,
    private readonly cover: HTMLElement,
    private readonly initial: HTMLElement,
  ) {
    // 连远端网关时封面是跨域图：不带这个属性，画布会被标记为「污染」，取色直接抛异常
    this.img.crossOrigin = "anonymous";
  }

  /** src 为 null 表示没有封面（离线预览、或服务端没读到图） */
  render(src: string | null, key: TrackId, seed: Pick<Track, "title" | "artist">): void {
    const ticket = ++this.seq;
    const letter = (seed.title || "♪").trim().charAt(0).toUpperCase();
    this.initial.textContent = letter || "♪";

    if (!src) {
      this.img.hidden = true;
      this.img.removeAttribute("src");
      this.cover.classList.remove("has-art");
      this.fallback(seed);
      return;
    }

    const cacheKey = String(key);
    const cached = this.cache.get(cacheKey);
    if (this.img.getAttribute("src") === src && this.img.complete && this.img.naturalWidth > 0) {
      this.img.hidden = false;
      this.cover.classList.add("has-art");
      if (cached) this.apply(cached);
      else this.extract(this.img, cacheKey);
      return;
    }

    this.img.hidden = true;
    this.img.alt = seed.title ? `${seed.title} 封面` : "封面";
    this.img.onload = () => {
      if (ticket !== this.seq) return;
      this.img.hidden = false;
      this.cover.classList.add("has-art");
      this.extract(this.img, cacheKey);
    };
    this.img.onerror = () => {
      if (ticket !== this.seq) return;
      this.img.hidden = true;
      this.cover.classList.remove("has-art");
      this.fallback(seed);
    };
    this.img.src = src;
  }

  /** 整页主色：`--accent` 三个变量跟着封面走 */
  apply(palette: Hsl): void {
    const root = document.documentElement.style;
    const { h, s, l } = palette;
    root.setProperty("--accent", `hsl(${h} ${s}% ${l}%)`);
    root.setProperty("--accent-2", `hsl(${h} ${Math.min(95, s + 12)}% ${Math.min(86, l + 14)}%)`);
    root.setProperty("--accent-soft", `hsl(${h} ${s}% ${l}% / 0.16)`);
  }

  /** 没有封面时的兜底配色：歌名 + 歌手哈希到色相环 */
  fallback(seed: Pick<Track, "title" | "artist">): void {
    const key = `${seed.title}|${seed.artist}`;
    const cached = this.cache.get(key);
    if (cached) {
      this.apply(cached);
      return;
    }
    let hash = 0;
    for (let i = 0; i < key.length; i += 1) hash = (hash * 31 + key.charCodeAt(i)) % 360;
    const palette: Hsl = { h: hash, s: 42, l: 60 };
    this.cache.set(key, palette);
    this.apply(palette);
  }

  private extract(img: HTMLImageElement, cacheKey: string): void {
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 24;
      canvas.height = 24;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      if (!ctx) throw new Error("no canvas");
      ctx.drawImage(img, 0, 0, 24, 24);
      const { data } = ctx.getImageData(0, 0, 24, 24);
      let r = 0;
      let g = 0;
      let b = 0;
      let weight = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 3] < 40) continue;
        const max = Math.max(data[i], data[i + 1], data[i + 2]);
        const min = Math.min(data[i], data[i + 1], data[i + 2]);
        const sat = max === 0 ? 0 : (max - min) / max;
        const w = 0.25 + sat * 2.2 + (max > 30 && max < 240 ? 0.6 : 0);
        r += data[i] * w;
        g += data[i + 1] * w;
        b += data[i + 2] * w;
        weight += w;
      }
      if (!weight) throw new Error("empty");
      const base = rgbToHsl(r / weight, g / weight, b / weight);
      const tuned: Hsl = {
        h: base.h,
        s: Math.min(78, Math.max(26, base.s * 1.15)),
        l: Math.min(70, Math.max(52, base.l)),
      };
      this.cache.set(cacheKey, tuned);
      this.apply(tuned);
    } catch {
      // 画布被拦（某些 WebView）或图片未就绪：退回哈希配色，不能让主色卡住不动
      this.fallback({ title: "♪", artist: cacheKey });
    }
  }
}
