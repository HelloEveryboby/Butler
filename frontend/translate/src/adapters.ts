/**
 * Butler Translate · 内置站点适配表
 *
 * 对齐沉浸式翻译「按站点开箱即用」的思路：对常用视频、漫画、会议站点给出
 * 经过整理的适配器（字幕/图片/会议字幕选择器），而不是只依赖通用启发式。
 * 其余未收录站点继续走通用正文/字幕/图片识别。
 *
 * 这份表由本仓库维护，随扩展一起分发，不依赖任何云端规则。
 */

namespace ButlerShared {
  export type AdapterKind = "video" | "manga" | "meeting";

  export interface SiteAdapter {
    id: string;
    name: string;
    kind: AdapterKind;
    /** 主机名后缀：example.com 同时匹配 www.example.com 与 m.example.com */
    hosts: string[];
    /** 字幕/会议字幕容器选择器（video / meeting） */
    captionSelector?: string;
    /** 字幕条目选择器（video / meeting） */
    captionItemSelector?: string;
    /** 漫画图片选择器（manga） */
    imageSelector?: string;
    note?: string;
  }

  export const SITE_ADAPTERS: SiteAdapter[] = [
    // ── 视频字幕 ──
    {
      id: "youtube",
      name: "YouTube",
      kind: "video",
      hosts: ["youtube.com", "youtu.be", "youtube-nocookie.com"],
      captionSelector: ".ytp-caption-window-container",
      captionItemSelector: ".ytp-caption-segment",
      note: "播放器内建字幕窗口，逐词 span 自动聚合成句",
    },
    {
      id: "bilibili",
      name: "哔哩哔哩",
      kind: "video",
      hosts: ["bilibili.com", "bilibili.tv"],
      captionSelector: ".bpx-player-subtitle-wrap, .bilibili-player-video-subtitle",
      captionItemSelector: ".bpx-player-subtitle-line, .diy-tag-content",
    },
    {
      id: "netflix",
      name: "Netflix",
      kind: "video",
      hosts: ["netflix.com"],
      captionSelector: ".player-timedtext, .watch-video--player-view",
      captionItemSelector: ".player-timedtext-text-container span",
    },
    {
      id: "primevideo",
      name: "Prime Video",
      kind: "video",
      hosts: ["primevideo.com", "amazon.com"],
      captionSelector: ".atvwebplayersdk-captions-text, .webPlayerSDKContainer",
      captionItemSelector: ".atvwebplayersdk-captions-text span",
    },
    {
      id: "disneyplus",
      name: "Disney+",
      kind: "video",
      hosts: ["disneyplus.com", "hotstar.com"],
      captionSelector: ".dss-subtitle-renderer, .shaka-text-container",
      captionItemSelector: ".dss-subtitle-renderer-line",
    },
    {
      id: "vimeo",
      name: "Vimeo",
      kind: "video",
      hosts: ["vimeo.com"],
      captionSelector: ".vp-captions, .vp-captions-text",
      captionItemSelector: ".vp-captions-text span",
    },
    {
      id: "twitch",
      name: "Twitch",
      kind: "video",
      hosts: ["twitch.tv"],
      captionSelector: ".video-captions, [data-a-target='player-captions']",
      captionItemSelector: "span",
    },
    {
      id: "tiktok",
      name: "TikTok / 抖音",
      kind: "video",
      hosts: ["tiktok.com", "douyin.com"],
      captionSelector: "[data-e2e='video-caption'], .subtitle-container",
      captionItemSelector: "span",
    },
    {
      id: "iqiyi",
      name: "爱奇艺",
      kind: "video",
      hosts: ["iqiyi.com"],
      captionSelector: ".iqp-player-subtitle, [class*='subtitle']",
      captionItemSelector: "span, p",
    },
    {
      id: "youku",
      name: "优酷",
      kind: "video",
      hosts: ["youku.com"],
      captionSelector: ".youku-player-subtitle, .h5player-subtitle, [class*='subtitle']",
      captionItemSelector: "span, p",
    },
    {
      id: "tencent-video",
      name: "腾讯视频",
      kind: "video",
      hosts: ["v.qq.com"],
      captionSelector: ".txp_caption_text, .txp_caption_box, [class*='subtitle']",
      captionItemSelector: ".txp_caption_text, span",
    },
    {
      id: "mgtv",
      name: "芒果 TV",
      kind: "video",
      hosts: ["mgtv.com"],
      captionSelector: ".mgtv-caption, [class*='subtitle']",
      captionItemSelector: "span, p",
    },
    {
      id: "ted",
      name: "TED",
      kind: "video",
      hosts: ["ted.com"],
      captionSelector: ".talk-transcript__subtitles, [class*='caption']",
      captionItemSelector: "span",
    },
    {
      id: "coursera",
      name: "Coursera",
      kind: "video",
      hosts: ["coursera.org"],
      captionSelector: ".rc-VideoControlsContainer [class*='caption'], .video-text",
      captionItemSelector: "span",
    },
    {
      id: "khanacademy",
      name: "Khan Academy",
      kind: "video",
      hosts: ["khanacademy.org"],
      captionSelector: ".ka-subtitle, [class*='caption']",
      captionItemSelector: "span",
    },
    {
      id: "udemy",
      name: "Udemy",
      kind: "video",
      hosts: ["udemy.com"],
      captionSelector: ".udlite-captions, [class*='captions-display']",
      captionItemSelector: "span",
    },
    {
      id: "nicovideo",
      name: "niconico",
      kind: "video",
      hosts: ["nicovideo.jp"],
      captionSelector: ".PlayerCaptionsContainer, [class*='captions']",
      captionItemSelector: "span",
    },

    // ── 漫画 / 图片 ──
    {
      id: "webtoons",
      name: "WEBTOON",
      kind: "manga",
      hosts: ["webtoons.com"],
      imageSelector: ".viewer_img, #_imageList img, img[id^='content_image'], .viewer-layout img",
      note: "长条条漫：竖排大图逐张气泡重绘",
    },
    {
      id: "pixiv",
      name: "Pixiv",
      kind: "manga",
      hosts: ["pixiv.net"],
      imageSelector: ".gtm-manga-viewer img, .gtm-illustration img, figure img, img[src*='illust']",
    },
    {
      id: "mangadex",
      name: "MangaDex",
      kind: "manga",
      hosts: ["mangadex.org"],
      imageSelector: ".reader-image, .page-image, img[src*='/data/']",
    },
    {
      id: "bato",
      name: "Bato.to",
      kind: "manga",
      hosts: ["bato.to", "batoto.tv"],
      imageSelector: ".page-img, .reader img, img[src*='/img/']",
    },
    {
      id: "mangakakalot",
      name: "MangaKakalot",
      kind: "manga",
      hosts: ["mangakakalot.com", "manganato.com", "readmanganato.com"],
      imageSelector: ".container-chapter-reader img, .reader img",
    },
    {
      id: "manhuagui",
      name: "漫画柜",
      kind: "manga",
      hosts: ["manhuagui.com", "m.hmanhuagui.com"],
      imageSelector: ".manga-page, .img-container img, img[src*='//i.hamreus.com']",
    },
    {
      id: "copymanga",
      name: "拷贝漫画",
      kind: "manga",
      hosts: ["copymanga.tv", "copymanga.site", "mangacopy.com"],
      imageSelector: ".comicContent img, .vertical-comic img, img[src*='mangafun']",
    },
    {
      id: "dmzj",
      name: "动漫之家",
      kind: "manga",
      hosts: ["dmzj.com", "idmzj.com"],
      imageSelector: ".u-comic-img, #comic_ img, img[src*='dmzj']",
    },
    {
      id: "comick",
      name: "Comick",
      kind: "manga",
      hosts: ["comick.io", "comick.app"],
      imageSelector: ".reader-image, img[src*='meo.comick.pictures']",
    },
    {
      id: "mangapark",
      name: "MangaPark",
      kind: "manga",
      hosts: ["mangapark.io", "mangapark.net"],
      imageSelector: ".mr-auto img, .page img, img[src*='/manga/']",
    },
    {
      id: "mangafire",
      name: "MangaFire",
      kind: "manga",
      hosts: ["mangafire.to"],
      imageSelector: ".reader-area img, .original img, img[src*='cdn']",
    },
    {
      id: "rawkuma",
      name: "RawKuma",
      kind: "manga",
      hosts: ["rawkuma.com", "rawkuma.net"],
      imageSelector: ".readerarea img, #readerarea img",
    },
    {
      id: "klmanga",
      name: "KLManga",
      kind: "manga",
      hosts: ["klmanga.com"],
      imageSelector: "#viewer img, .reader img",
    },
    {
      id: "senmanga",
      name: "Sen Manga",
      kind: "manga",
      hosts: ["raw.senmanga.com"],
      imageSelector: "#page img, .reader img",
    },
    {
      id: "mangareader",
      name: "MangaReader",
      kind: "manga",
      hosts: ["mangareader.net", "mangapanda.com"],
      imageSelector: "#imgholder img, #img img",
    },

    // ── 会议同传 ──
    {
      id: "google-meet",
      name: "Google Meet",
      kind: "meeting",
      hosts: ["meet.google.com"],
      captionSelector: "[jsname='tgaKEf'], [data-caption-content], div[aria-live='polite']",
      captionItemSelector: "[jsname='tgaKEf']",
      note: "读取 Meet 自带实时字幕（CC）并翻译成双语浮层",
    },
    {
      id: "zoom-web",
      name: "Zoom Web",
      kind: "meeting",
      hosts: ["zoom.us", "zoom.com"],
      captionSelector:
        "#live-transcription-subtitle, .live-transcription-subtitle, [class*='live-transcription'], [class*='closed-caption']",
      captionItemSelector: "span, div",
    },
    {
      id: "teams",
      name: "Microsoft Teams",
      kind: "meeting",
      hosts: ["teams.microsoft.com", "teams.live.com", "teams.cloud.microsoft"],
      captionSelector:
        "[data-tid='closed-caption-text'], [data-tid='closed-captions-renderer'], [class*='captions-renderer']",
      captionItemSelector: "[data-tid='closed-caption-text'], span",
    },
    {
      id: "tencent-meeting",
      name: "腾讯会议",
      kind: "meeting",
      hosts: ["meeting.tencent.com", "voovmeeting.com"],
      captionSelector: "[class*='subtitle'], [class*='caption'], .txmeeting-subtitle",
      captionItemSelector: "span, p",
    },
    {
      id: "feishu-meeting",
      name: "飞书会议",
      kind: "meeting",
      hosts: ["vc.feishu.cn", "feishu.cn", "larkoffice.com", "larksuite.com"],
      captionSelector: "[class*='subtitle'], [class*='caption'], [data-testid*='subtitle']",
      captionItemSelector: "span, p",
    },
    {
      id: "webex",
      name: "Webex",
      kind: "meeting",
      hosts: ["webex.com"],
      captionSelector: "[class*='captions'], [class*='transcript'], [aria-live='polite']",
      captionItemSelector: "span, p",
    },
  ];

  export function hostMatchesAdapter(host: string, hosts: string[]): boolean {
    const h = String(host || "").toLowerCase();
    return hosts.some((base) => {
      const b = String(base || "").toLowerCase();
      return h === b || h.endsWith(`.${b}`);
    });
  }

  /** 根据当前页面 URL 匹配内置站点适配器；没有命中返回 null。 */
  export function matchSiteAdapter(url: string): SiteAdapter | null {
    let parsed: URL;
    try {
      parsed = new URL(url);
    } catch {
      return null;
    }
    if (!/^https?:$/.test(parsed.protocol)) return null;
    for (const adapter of SITE_ADAPTERS) {
      if (hostMatchesAdapter(parsed.hostname, adapter.hosts)) return adapter;
    }
    return null;
  }

  export function siteAdaptersByKind(kind: AdapterKind): SiteAdapter[] {
    return SITE_ADAPTERS.filter((adapter) => adapter.kind === kind);
  }
}
