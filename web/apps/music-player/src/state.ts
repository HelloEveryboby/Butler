/** 全局状态。刻意保持一个可变单例：播放器是单窗口单实例的东西，引不进第二份真相。 */

import { filterTracks } from "./format";
import type { Mode, MusicStatus, Playlist, Tab, Track } from "./types";

export const MODE: Mode = location.protocol === "file:" ? "local" : "server";

export interface AppState {
  /** 初始由协议决定（file:// 是 local），单文件版可以手动「连接 Butler」切到 server */
  mode: Mode;
  token: string;
  base: string;
  library: Track[];
  recent: Track[];
  playlists: Playlist[];
  playlistId: number | null;
  playlistTracks: Track[];
  status: MusicStatus | null;
  /** 目录列表的界面副本，与 status.folders 同步，改动后立刻反映到弹层 */
  folders: string[];
  tab: Tab;
  query: string;
  /** 拖进来 / 选进来的本地文件，key → File；离线预览与临时试听都靠它 */
  localFiles: Map<string, File>;
  localTracks: Track[];
  /** 服务端曲库是否已经连上（离线模式永远 false） */
  online: boolean;
}

export const state: AppState = {
  mode: MODE,
  token: "",
  base: "",
  library: [],
  recent: [],
  playlists: [],
  playlistId: null,
  playlistTracks: [],
  status: null,
  folders: [],
  tab: "library",
  query: "",
  localFiles: new Map<string, File>(),
  localTracks: [],
  online: false,
};

/** 当前标签页对应的曲目（已按搜索词过滤） */
export function currentItems(): Track[] {
  if (state.tab === "library") return filterTracks(state.library, state.query);
  if (state.tab === "recent") return filterTracks(state.recent, state.query);
  if (state.tab === "playlists") {
    return state.playlistId === null ? [] : filterTracks(state.playlistTracks, state.query);
  }
  return [];
}
