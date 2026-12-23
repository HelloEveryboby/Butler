/**
 * AUTO-GENERATED — 由 web/scripts/gen-types.mjs 从 web/contract.json 生成。
 * 字段来源：butler/core/schedule_api.py
 * 不要手改；改 Python 的字段表后重新导出契约再生成。
 */

export type Mode = "continue" | "new" | "standalone";
export type NotifyPolicy = "important" | "every" | "failures" | "off";
export type NotifyChannel = "desktop" | "im";
export type ScheduleKind = "once" | "every_minutes" | "every_hours" | "daily" | "weekdays" | "weekly" | "monthly" | "cron";

export interface Choice {
  value: string;
  label: string;
  needs?: string[];
}

export interface TaskPolicy {
  allow_domains: string[];
  deny_domains: string[];
  read_only: boolean;
  allow_spend: boolean;
  max_spend: number | null;
  max_actions: number;
}

export interface ScheduleTask {
  id: string;
  name: string;
  description: string;
  prompt: string;
  plan: string;
  schedule: Record<string, unknown>;
  timezone: string;
  mode: Mode;
  session_id: string | null;
  model: string | null;
  workdir: string | null;
  worktree: boolean;
  notify_policy: NotifyPolicy;
  notify_channel: NotifyChannel;
  policy: TaskPolicy;
  policy_text: string;
  enabled: boolean;
  deleted: boolean;
  next_run: number | null;
  next_run_local: string | null;
  last_run: number | null;
  last_run_local: string | null;
  last_status: string | null;
  last_error: string | null;
  missed_count: number;
  deferrals: number;
}

export interface RunRecord {
  run_id: string;
  task_id: string;
  task_name: string;
  status: string;
  trigger: string;
  started_at: number;
  finished_at: number | null;
  duration_ms: number | null;
  session_id: string | null;
  missed: number;
  evidence: string[];
  output: string;
  output_truncated: boolean;
  output_length: number;
  error: string | null;
  started_local: string | null;
  finished_local: string | null;
}

export interface ExecutorStatus {
  mode: "agent" | "event";
  llm_ready: boolean;
  provider: string;
}

export interface ScheduleMeta {
  success: boolean;
  executor: ExecutorStatus;
  kinds: Choice[];
  modes: Choice[];
  notify_policies: Choice[];
  notify_channels: Choice[];
  statuses: string[];
  policies_ok: string[];
}

export interface TaskListResponse {
  success: boolean;
  tasks: ScheduleTask[];
  count: number;
  server_time: number;
}

export interface TaskDetailResponse {
  success: boolean;
  task: ScheduleTask;
  runs: RunRecord[];
}

export interface RunNowResponse {
  success: boolean;
  run: RunRecord | null;
  task: ScheduleTask;
  error?: string;
  code?: string;
}

export interface ErrorResponse {
  success: false;
  error: string;
  code?: string;
  allowed?: string[];
}

export const SCHEDULE_ACTIONS = ["meta","list","get","runs","create","update","control","run_now"] as const;
export const SCHEDULE_BASE_PATH = "/api/features/schedule";

export const ROUTES = [
  {
    "method": "POST",
    "path": "/api/e2e/exec/{module}/{action}",
    "operationId": "e2e_exec_api_e2e_exec__module___action__post",
    "summary": "E2E Exec"
  },
  {
    "method": "GET",
    "path": "/api/e2e/info",
    "operationId": "e2e_info_api_e2e_info_get",
    "summary": "E2E Info"
  },
  {
    "method": "POST",
    "path": "/api/features/{module}/{action}",
    "operationId": "features_api_api_features__module___action__post",
    "summary": "Features Api"
  },
  {
    "method": "GET",
    "path": "/api/music/albums",
    "operationId": "music_albums_api_music_albums_get",
    "summary": "Music Albums"
  },
  {
    "method": "GET",
    "path": "/api/music/cover/{track_id}",
    "operationId": "music_cover_api_music_cover__track_id__get",
    "summary": "Music Cover"
  },
  {
    "method": "POST",
    "path": "/api/music/folders",
    "operationId": "music_folders_api_music_folders_post",
    "summary": "Music Folders"
  },
  {
    "method": "GET",
    "path": "/api/music/lyrics/{track_id}",
    "operationId": "music_lyrics_api_music_lyrics__track_id__get",
    "summary": "Music Lyrics"
  },
  {
    "method": "POST",
    "path": "/api/music/play",
    "operationId": "music_play_api_music_play_post",
    "summary": "Music Play"
  },
  {
    "method": "GET",
    "path": "/api/music/playlists",
    "operationId": "playlists_api_music_playlists_get",
    "summary": "Playlists"
  },
  {
    "method": "POST",
    "path": "/api/music/playlists",
    "operationId": "playlist_create_api_music_playlists_post",
    "summary": "Playlist Create"
  },
  {
    "method": "DELETE",
    "path": "/api/music/playlists/{playlist_id}",
    "operationId": "playlist_delete_api_music_playlists__playlist_id__delete",
    "summary": "Playlist Delete"
  },
  {
    "method": "GET",
    "path": "/api/music/playlists/{playlist_id}/tracks",
    "operationId": "playlist_tracks_api_music_playlists__playlist_id__tracks_get",
    "summary": "Playlist Tracks"
  },
  {
    "method": "POST",
    "path": "/api/music/playlists/{playlist_id}/tracks",
    "operationId": "playlist_add_api_music_playlists__playlist_id__tracks_post",
    "summary": "Playlist Add"
  },
  {
    "method": "DELETE",
    "path": "/api/music/playlists/{playlist_id}/tracks/{track_id}",
    "operationId": "playlist_remove_api_music_playlists__playlist_id__tracks__track_id__delete",
    "summary": "Playlist Remove"
  },
  {
    "method": "GET",
    "path": "/api/music/recent",
    "operationId": "music_recent_api_music_recent_get",
    "summary": "Music Recent"
  },
  {
    "method": "POST",
    "path": "/api/music/scan",
    "operationId": "music_scan_api_music_scan_post",
    "summary": "Music Scan"
  },
  {
    "method": "GET",
    "path": "/api/music/status",
    "operationId": "music_status_api_music_status_get",
    "summary": "Music Status"
  },
  {
    "method": "GET",
    "path": "/api/music/stream/{track_id}",
    "operationId": "music_stream_api_music_stream__track_id__get",
    "summary": "Music Stream"
  },
  {
    "method": "GET",
    "path": "/api/music/tracks",
    "operationId": "music_tracks_api_music_tracks_get",
    "summary": "Music Tracks"
  },
  {
    "method": "GET",
    "path": "/health",
    "operationId": "health_check_health_get",
    "summary": "Health Check"
  },
  {
    "method": "GET",
    "path": "/healthz",
    "operationId": "liveness_probe_healthz_get",
    "summary": "Liveness Probe"
  },
  {
    "method": "GET",
    "path": "/readyz",
    "operationId": "readiness_probe_readyz_get",
    "summary": "Readiness Probe"
  },
  {
    "method": "POST",
    "path": "/sensor/data",
    "operationId": "post_sensor_data_sensor_data_post",
    "summary": "Post Sensor Data"
  }
] as const;
