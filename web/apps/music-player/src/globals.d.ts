/** 仅供 TypeScript 认识的全局：桌面壳调用的 `window.__aura`、旧 WebView 的 webkitAudioContext。 */

import type { Mode } from "./types";

declare global {
  interface Window {
    webkitAudioContext?: typeof AudioContext;
    __aura?: {
      toggle(): void;
      next(): void;
      prev(): void;
      seek(seconds: number): void;
      state(): {
        mode: Mode;
        playing: boolean;
        track: string | null;
        count: number;
        library: number;
        time: number;
        duration: number;
      };
    };
  }
}

export {};
