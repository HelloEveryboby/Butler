/** 右侧曲目列表：曲库 / 最近 / 歌单三个分区共用一套行渲染。 */

import { $, el } from "./dom";
import { fmtTime } from "./format";
import type { Player } from "./player";
import { currentItems, state } from "./state";
import type { QueueKind, Track } from "./types";

export interface ListActions {
  /** 用「当前可见的这份列表」当队列，从第 index 首开始放 */
  play(queue: Track[], kind: QueueKind, index: number): void;
  addToPlaylist(track: Track): void;
  openPlaylist(id: number): void;
  backToPlaylists(): void;
  createPlaylist(): void;
  startScan(): void;
  openFolders(): void;
  pickLocalFiles(): void;
  /** 离线单文件版连回本机网关 */
  connect(): void;
}

export interface ListContext {
  player: Player;
  actions: ListActions;
}

/** 服务端用 id 认人，本地/临时文件用「文件名-大小」的 key 认人 */
function sameTrack(a: Track, b: Track): boolean {
  if (a.key || b.key) return (a.key ?? a.id) === (b.key ?? b.id);
  return a.id === b.id;
}

export function renderList(ctx: ListContext): void {
  const list = $("list");
  list.replaceChildren();
  if (state.tab === "playlists" && state.playlistId !== null) {
    list.append(playlistHeader(ctx));
  }
  const items = currentItems();
  if (!items.length) {
    list.append(emptyState(ctx));
    return;
  }
  const frag = document.createDocumentFragment();
  items.forEach((track, index) => frag.append(row(ctx, track, index)));
  list.append(frag);
}

/** 播放/暂停只改高亮，不重建整张列表——两千首时重建一次是能感觉到的卡顿 */
export function paintActiveRow(player: Player): void {
  const active = document.querySelector("#list .row.active");
  if (!active) return;
  active.classList.toggle("playing", player.playing && !!player.current);
}

function row(ctx: ListContext, track: Track, index: number): HTMLElement {
  const { player } = ctx;
  const node = el("div", "row");
  node.setAttribute("role", "listitem");
  if (player.current && sameTrack(player.current, track)) {
    node.classList.add("active");
    if (player.playing) node.classList.add("playing");
  }
  node.append(el("span", "idx", String(index + 1)));

  const box = el("div");
  box.append(el("div", "title", track.title || "未命名"));
  const sub = [track.artist || "未知艺术家"];
  if (track.album) sub.push(track.album);
  box.append(el("div", "sub", sub.join(" · ")));
  node.append(box);

  node.append(el("span", "dur", fmtTime(track.duration)));

  const add = el("button", "add", "+");
  add.type = "button";
  add.title = "加入歌单";
  add.addEventListener("click", (event) => {
    event.stopPropagation();
    ctx.actions.addToPlaylist(track);
  });
  node.append(add);

  node.addEventListener("click", () => {
    const queue = currentItems();
    const at = queue.indexOf(track);
    ctx.actions.play(queue, state.tab, at >= 0 ? at : index);
  });
  return node;
}

function playlistHeader(ctx: ListContext): HTMLElement {
  const wrap = el("div", "row");
  wrap.style.gridTemplateColumns = "30px 1fr auto";
  const back = el("button", "add", "‹");
  back.type = "button";
  back.style.opacity = "1";
  back.title = "返回歌单列表";
  back.addEventListener("click", (event) => {
    event.stopPropagation();
    ctx.actions.backToPlaylists();
  });
  wrap.append(back);

  const found = state.playlists.find((item) => item.id === state.playlistId);
  wrap.append(el("div", "title", found ? found.name : "歌单"));

  const play = el("button", "mini", "▶");
  play.type = "button";
  play.title = "播放整个歌单";
  play.addEventListener("click", (event) => {
    event.stopPropagation();
    const items = currentItems();
    if (items.length) ctx.actions.play(items, "playlists", 0);
  });
  wrap.append(play);
  return wrap;
}

function emptyState(ctx: ListContext): HTMLElement {
  const wrap = el("div", "empty");

  if (state.query) {
    wrap.append(el("h2", null, "没有匹配的歌"));
    wrap.append(el("p", null, "试试更短的关键词，或者清空搜索。"));
    return wrap;
  }
  if (state.tab === "recent") {
    wrap.append(el("h2", null, "还没有播放记录"));
    wrap.append(el("p", null, "放一首歌，这里就会记下来。"));
    return wrap;
  }
  if (state.tab === "playlists" && state.playlistId !== null) {
    wrap.append(el("h2", null, "这个歌单还空着"));
    wrap.append(el("p", null, "在曲库里把鼠标移到歌上，点右侧的 + 加进来。"));
    return wrap;
  }
  if (state.tab === "playlists") {
    wrap.append(el("h2", null, "歌单是空的"));
    wrap.append(el("p", null, "用一个歌单把「跑步」「写代码」分开。"));
    const btn = el("button", "btn", "新建歌单");
    btn.type = "button";
    btn.addEventListener("click", () => ctx.actions.createPlaylist());
    wrap.append(btn);
    return wrap;
  }
  if (state.mode === "local") {
    wrap.append(el("h2", null, "离线预览模式"));
    wrap.append(el("p", null, "双击打开时没有后端，只能临时试听。选几首歌就能看到整套界面："));
    const btn = el("button", "btn", "选择音乐文件");
    btn.type = "button";
    btn.addEventListener("click", () => ctx.actions.pickLocalFiles());
    wrap.append(btn);
    const link = el("button", "btn plain", "连接 Butler 曲库");
    link.type = "button";
    link.addEventListener("click", () => ctx.actions.connect());
    wrap.append(link);
    wrap.append(el("p", null, "接上正在跑的 Butler，这里就是家里那整份曲库，不用重新索引。"));
    return wrap;
  }
  wrap.append(el("h2", null, "曲库还是空的"));
  wrap.append(el("p", null, "把音乐放进下面这个目录，然后点「扫描」。不改名、不移动，只读索引："));
  const folder = state.status?.folders[0] ?? state.status?.default_folder ?? "";
  if (folder) wrap.append(el("div", "path", folder));
  const scan = el("button", "btn", "开始扫描");
  scan.type = "button";
  scan.addEventListener("click", () => ctx.actions.startScan());
  wrap.append(scan);
  const dir = el("button", "btn plain", "换个目录");
  dir.type = "button";
  dir.addEventListener("click", () => ctx.actions.openFolders());
  wrap.append(dir);
  return wrap;
}
