/** 音乐播放器的数据类型——与 `butler/core/music/library.py` 的返回结构一一对应。 */

export type Mode = "server" | "local";

/** 列表分区：曲库 / 最近 / 歌单 */
export type Tab = "library" | "recent" | "playlists";

/** 播放队列的来源，用来在列表里高亮「正在放的是哪一份队列」 */
export type QueueKind = Tab;

export type RepeatMode = "off" | "all" | "one";

export type TrackId = number | string;

export interface Track {
  id: TrackId;
  /** 离线预览时用 `文件名-大小` 当主键；服务端曲目没有这个字段 */
  key?: string;
  title: string;
  artist: string;
  album: string;
  year?: number | null;
  track_no?: number | null;
  /** 秒；0 表示没读出来 */
  duration: number;
  ext?: string;
  size?: number;
  path?: string;
  has_cover: boolean;
  last_played?: number;
}

export interface Playlist {
  id: number;
  name: string;
  count: number;
}

/** `library.status()` 返回的扫描记录 */
export interface ScanReport {
  at?: string;
  duration_ms?: number;
  added?: number;
  skipped?: number;
  removed?: number;
  total?: number;
  [key: string]: unknown;
}

export interface MusicStatus {
  folders: string[];
  default_folder: string;
  tracks: number;
  albums: number;
  playlists: number;
  scanning: boolean;
  last_scan: ScanReport | null;
  db: string;
}

export interface LyricLine {
  /** 秒 */
  t: number;
  text: string;
}
