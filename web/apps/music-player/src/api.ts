/**
 * `/api/music/*` 的类型化封装。
 *
 * 两件必须记住的事：
 *   1. `<audio src>` 与 `<img src>` 发不出自定义请求头，所以鉴权走 `?token=`；
 *   2. 令牌可能后置（首次 401 弹输入框），所以每次请求现读 `state`，不缓存实例。
 */

import { state } from "./state";
import type { MusicStatus, Playlist, Track } from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** 媒体地址：带令牌，供 audio / img 直接用 */
export function apiUrl(path: string): string {
  const sep = path.includes("?") ? "&" : "?";
  return `${state.base}/api/music${path}${sep}token=${encodeURIComponent(state.token)}`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(apiUrl(path), {
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: string };
      detail = body.detail || detail;
    } catch {
      /* 非 JSON 错误体，保留 statusText */
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

function post<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

interface TracksPayload {
  items?: Track[];
  total?: number;
}

interface StatusPayload {
  status: MusicStatus;
}

export const api = {
  status: () => request<StatusPayload>("/status"),

  tracks: (limit = 2000) => request<TracksPayload>(`/tracks?limit=${limit}`),

  recent: (limit = 30) => request<TracksPayload>(`/recent?limit=${limit}`),

  recordPlay: (trackId: number) => post<{ success: boolean }>("/play", { track_id: trackId }),

  lyrics: (trackId: number) =>
    request<{ track_id: number; lyrics: string }>(`/lyrics/${trackId}`),

  playlists: () => request<{ items?: Playlist[] }>("/playlists"),

  createPlaylist: (name: string) => post<{ id: number }>("/playlists", { name }),

  playlistTracks: (playlistId: number) =>
    request<TracksPayload>(`/playlists/${playlistId}/tracks`),

  addToPlaylist: (playlistId: number, trackId: number) =>
    post<{ success: boolean }>(`/playlists/${playlistId}/tracks`, { track_id: trackId }),

  scan: (full = true) => post<{ started: boolean; scanning: boolean }>("/scan", { full }),

  addFolder: (path: string) => post<{ folders?: string[] }>("/folders", { path }),

  removeFolder: (path: string) =>
    post<{ folders?: string[] }>("/folders", { action: "remove", path }),
};
