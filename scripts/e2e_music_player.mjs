/**
 * 音乐播放器的真机交互验收（CDP）。
 *
 * 为什么要这么测：截图只能证明「画出来了」，证明不了「点了有反应」。
 * 这里发的是浏览器输入管线里的可信鼠标/键盘事件（带用户激活），<audio>.play()
 * 不会被自动播放策略拦掉，所以 currentTime 真的在走。
 *
 * 前置：
 *   python3 -m uvicorn butler.core.api:app --port 5057
 *   chromium --headless=new --remote-debugging-port=9222 --autoplay-policy=no-user-gesture-required \
 *            --no-sandbox --user-data-dir=/tmp/cdp-profile about:blank
 * 用法：
 *   node scripts/e2e_music_player.mjs <token> [截图目录]
 *   token 来自 data/api_token（python3 -c "from butler.core.api_token import read_api_token; print(read_api_token())"）
 */

const TOKEN = process.argv[2];
const OUT = process.argv[3] || "/tmp";
const BROWSER = "http://127.0.0.1:9222";
const APP = process.env.BUTLER_BASE || "http://127.0.0.1:5057";
const STANDALONE =
  process.env.BUTLER_STANDALONE || new URL("../音乐播放器.html", import.meta.url).pathname;
const { existsSync } = await import("node:fs");

const results = [];
function check(name, ok, detail = "") {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      }
    };
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
}

async function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });
  return new CDP(ws);
}

async function newPage(url) {
  const res = await fetch(`${BROWSER}/json/new?${encodeURIComponent(url)}`, { method: "PUT" });
  const target = await res.json();
  const cdp = await connect(target.webSocketDebuggerUrl);
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Page.bringToFront");
  return { cdp, targetId: target.id };
}

async function evaluate(cdp, expression) {
  const res = await cdp.send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (res.exceptionDetails) {
    const description = res.exceptionDetails.exception?.description || res.exceptionDetails.text;
    throw new Error(description);
  }
  return res.result.value;
}

async function waitFor(cdp, expression, timeout = 8000, label = expression) {
  const start = Date.now();
  for (;;) {
    let value;
    try {
      value = await evaluate(cdp, expression);
    } catch {
      value = undefined;
    }
    if (value) return value;
    if (Date.now() - start > timeout) throw new Error(`等待超时：${label}`);
    await new Promise((resolve) => setTimeout(resolve, 120));
  }
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** 可信点击：走浏览器输入管线，会产生用户激活，<audio>.play() 才不会被拦 */
async function click(cdp, selector, index = 0) {
  const box = await evaluate(
    cdp,
    `(() => {
       const node = document.querySelectorAll(${JSON.stringify(selector)})[${index}];
       if (!node) return null;
       node.scrollIntoView({block: 'center'});
       const r = node.getBoundingClientRect();
       return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
     })()`,
  );
  if (!box) throw new Error(`找不到元素：${selector}[${index}]`);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: box.x, y: box.y });
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mousePressed",
    x: box.x,
    y: box.y,
    button: "left",
    clickCount: 1,
  });
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mouseReleased",
    x: box.x,
    y: box.y,
    button: "left",
    clickCount: 1,
  });
}

/** 在 iframe 内部点：同源可以算出坐标，但事件必须发给顶层页面才算可信输入 */
async function clickInFrame(cdp, frameSelector, selector, index = 0) {
  const box = await evaluate(
    cdp,
    `(() => {
       const frame = document.querySelector(${JSON.stringify(frameSelector)});
       if (!frame || !frame.contentDocument) return null;
       const node = frame.contentDocument.querySelectorAll(${JSON.stringify(selector)})[${index}];
       if (!node) return null;
       node.scrollIntoView({ block: 'center' });
       const r = node.getBoundingClientRect();
       const f = frame.getBoundingClientRect();
       return { x: Math.round(f.x + r.x + r.width / 2), y: Math.round(f.y + r.y + r.height / 2) };
     })()`,
  );
  if (!box) throw new Error(`iframe 里找不到元素：${selector}[${index}]`);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: box.x, y: box.y });
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mousePressed",
    x: box.x,
    y: box.y,
    button: "left",
    clickCount: 1,
  });
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mouseReleased",
    x: box.x,
    y: box.y,
    button: "left",
    clickCount: 1,
  });
}

const KEYS = {
  " ": { code: "Space", keyCode: 32, text: " " },
  m: { code: "KeyM", keyCode: 77, text: "m" },
  n: { code: "KeyN", keyCode: 78, text: "n" },
  l: { code: "KeyL", keyCode: 76, text: "l" },
};

async function press(cdp, key) {
  const spec = KEYS[key];
  await cdp.send("Input.dispatchKeyEvent", {
    type: "keyDown",
    key,
    code: spec.code,
    windowsVirtualKeyCode: spec.keyCode,
    nativeVirtualKeyCode: spec.keyCode,
    text: spec.text,
  });
  await cdp.send("Input.dispatchKeyEvent", {
    type: "keyUp",
    key,
    code: spec.code,
    windowsVirtualKeyCode: spec.keyCode,
    nativeVirtualKeyCode: spec.keyCode,
  });
}

async function shot(cdp, name) {
  const { data } = await cdp.send("Page.captureScreenshot", { format: "png" });
  const { writeFile } = await import("node:fs/promises");
  await writeFile(`${OUT}/${name}.png`, Buffer.from(data, "base64"));
  console.log(`     screenshot → ${OUT}/${name}.png`);
}

const TOAST = "document.getElementById('toast').hidden ? '' : document.getElementById('toast').textContent";

/* ----------------------------------------------------------- 播放器页 */

const { cdp: page } = await newPage(`${APP}/ui/music/#t=${TOKEN}`);
await page.send("Emulation.setDeviceMetricsOverride", {
  width: 1440,
  height: 900,
  deviceScaleFactor: 1,
  mobile: false,
});

await waitFor(page, "window.__aura && __aura.state().library === 8", 15000, "曲库 8 首");
const boot = await evaluate(page, "__aura.state()");
check("页面启动即连上曲库", boot.library === 8, JSON.stringify(boot));

const idleTitle = await evaluate(page, "document.getElementById('now-title').textContent");
check("空态文案是引导而不是空白", idleTitle.includes("选一首"), idleTitle);

const rows = await evaluate(page, "document.querySelectorAll('#list .row').length");
check("列表渲染出 8 行", rows === 8, `rows=${rows}`);

// 可信点击第 5 首（潮汐）
await click(page, "#list .row", 4);
await sleep(1800);
const playing = await evaluate(page, "__aura.state()");
check("点一行就开始放", playing.playing === true && playing.track === "潮汐", JSON.stringify(playing));

const audio = await evaluate(
  page,
  "(() => { const a = document.getElementById('audio'); return { duration: a.duration, ready: a.readyState, paused: a.paused, time: a.currentTime, volume: Number(a.volume.toFixed(2)) }; })()",
);
check(
  "音频真的解码了（有总时长）",
  Number.isFinite(audio.duration) && audio.duration > 60,
  `duration=${audio.duration?.toFixed(1)} readyState=${audio.ready}`,
);
check("播放时钟在走（不是摆样子）", audio.time > 0.2, `currentTime=${audio.time?.toFixed(2)}`);
check("播放时没有弹错误提示", (await evaluate(page, TOAST)) === "", await evaluate(page, TOAST));

await shot(page, "ts-01-playing");

// 拖进度（与拖进度条同一个入口）
await evaluate(page, "__aura.seek(30); true");
await sleep(400);
const seeked = await evaluate(page, "document.getElementById('audio').currentTime");
check("进度跳转生效", Math.abs(seeked - 30) < 2.5, `currentTime=${seeked.toFixed(2)}`);
const fill = await evaluate(page, "document.getElementById('track-fill').style.width");
check("进度条视觉同步", parseFloat(fill) > 20 && parseFloat(fill) < 90, `width=${fill}`);

await click(page, "#btn-next");
await sleep(800);
const next = await evaluate(page, "__aura.state()");
check("下一首按钮切歌", next.track === "长夜", JSON.stringify(next));

await press(page, " ");
await sleep(400);
check("空格能暂停", (await evaluate(page, "__aura.state().playing")) === false);
await press(page, " ");
await sleep(700);
check("空格能继续", (await evaluate(page, "__aura.state().playing")) === true);

await evaluate(
  page,
  "(() => { const v = document.getElementById('vol'); v.value = '40'; v.dispatchEvent(new Event('input', {bubbles: true})); return true; })()",
);
await sleep(200);
const vol = await evaluate(page, "document.getElementById('audio').volume");
check("音量滑块真的改了音量", Math.abs(vol - 0.4) < 0.02, `volume=${vol}`);
await press(page, "m");
await sleep(250);
check("M 静音", (await evaluate(page, "document.getElementById('audio').volume")) === 0);
await press(page, "m");
await sleep(200);

const repeat0 = await evaluate(page, "document.getElementById('btn-repeat').title");
await click(page, "#btn-repeat");
const repeat1 = await evaluate(page, "document.getElementById('btn-repeat').title");
await click(page, "#btn-repeat");
const repeat2 = await evaluate(page, "document.getElementById('btn-repeat').textContent");
await click(page, "#btn-repeat");
const repeat3 = await evaluate(page, "document.getElementById('btn-repeat').title");
check(
  "循环三态可切换",
  repeat0.includes("关") && repeat1.includes("列表") && repeat2.includes("¹") && repeat3.includes("关"),
  `${repeat0} → ${repeat1} → ${repeat2} → ${repeat3}`,
);

await click(page, "#btn-shuffle");
const shuffleOn = await evaluate(page, "document.getElementById('btn-shuffle').classList.contains('active')");
await click(page, "#btn-shuffle");
check("随机开关有 active 反馈", shuffleOn === true);

await evaluate(
  page,
  "(() => { const q = document.getElementById('q'); q.value = '夜航'; q.dispatchEvent(new Event('input', {bubbles: true})); return true; })()",
);
await sleep(250);
const filtered = await evaluate(page, "document.querySelectorAll('#list .row').length");
check("搜索过滤", filtered === 1, `rows=${filtered}`);

await click(page, "#list .row", 0);
await sleep(1200);
await click(page, "#btn-lyrics");
await sleep(900);
const lyricLines = await evaluate(page, "document.querySelectorAll('#lyrics-body .lyric-line').length");
const lyricVisible = await evaluate(page, "!document.getElementById('lyrics').hidden");
const lyricOn = await evaluate(
  page,
  "(() => { const n = document.querySelector('#lyrics-body .lyric-line.on'); return n ? n.textContent : ''; })()",
);
check("歌词抽屉打开并有内容", lyricVisible && lyricLines >= 3, `lines=${lyricLines}`);
check("播放中有一行正在高亮", lyricOn.length > 0, `on="${lyricOn}"`);
await shot(page, "ts-02-lyrics");

await evaluate(
  page,
  "(() => { const q = document.getElementById('q'); q.value = ''; q.dispatchEvent(new Event('input', {bubbles: true})); return true; })()",
);
await click(page, '[data-tab="recent"]');
await sleep(900);
const recent = await evaluate(page, "document.querySelectorAll('#list .row').length");
check("「最近」标签有播放记录", recent >= 2, `rows=${recent}`);
await click(page, '[data-tab="library"]');
await sleep(300);

/* ----------------------------------------------------------- 手机宽度 */

await page.send("Emulation.setDeviceMetricsOverride", {
  width: 500,
  height: 900,
  deviceScaleFactor: 2,
  mobile: true,
});
await sleep(700);
await evaluate(page, "document.getElementById('lyrics').hidden = true; true");
await shot(page, "ts-03-mobile");

/* ----------------------------------------------------------- 面板第七屏 */

const { cdp: panel } = await newPage(`${APP}/ui/app/#t=${TOKEN}`);
await panel.send("Emulation.setDeviceMetricsOverride", {
  width: 1440,
  height: 900,
  deviceScaleFactor: 1,
  mobile: false,
});
await waitFor(panel, "!!document.querySelector('.rail')", 12000, "面板骨架");
await waitFor(
  panel,
  "[...document.querySelectorAll('.rail-item')].some((n) => n.textContent.trim() === '音乐')",
  15000,
  "面板导航项",
);
// 等首屏真正画完再点（模拟用户看到内容后再点导航）
await sleep(2500);
const navIndex = await evaluate(
  panel,
  "[...document.querySelectorAll('.rail-item')].findIndex((n) => n.textContent.trim() === '音乐')",
);
// 面板导航不是媒体手势敏感的，用 DOM click 更稳（可信鼠标在画布缩放时点不准）
await evaluate(panel, `document.querySelectorAll('.rail-item')[${navIndex}].click(); true`);
await sleep(2500);
const frameInfo = await evaluate(
  panel,
  `(() => {
     const frame = document.querySelector('.music-frame');
     if (!frame) return { frame: false, view: (document.querySelector('#view')?.textContent || '').slice(0, 160) };
     let aura = null;
     try { aura = frame.contentWindow.__aura.state(); } catch (error) { aura = String(error); }
     return { frame: true, src: frame.getAttribute('src'), aura };
   })()`,
);
check(
  "面板第七屏嵌入了播放器且能读到状态",
  frameInfo.frame === true && frameInfo.aura && frameInfo.aura.library === 8,
  JSON.stringify(frameInfo),
);
const stale = await evaluate(
  panel,
  "(() => { const t = document.querySelector('#view').textContent; return t.includes('上手还有几步') ? t.slice(0, 80) : ''; })()",
);
check("切屏后没有上一屏的残留内容", stale === "", stale);
await shot(panel, "ts-04-panel");

// 切屏保活：iframe 挂在 body 级舞台上，切走只隐藏，播放不应该断
await clickInFrame(panel, ".music-frame", "#list .row", 0);
await waitFor(
  panel,
  "document.querySelector('.music-frame').contentWindow.__aura.state().playing === true",
  9000,
  "面板内开始播放",
);
const beforeSwitch = await evaluate(
  panel,
  "document.querySelector('.music-frame').contentWindow.__aura.state()",
);
const chatIndex = await evaluate(
  panel,
  "[...document.querySelectorAll('.rail-item')].findIndex((n) => n.textContent.trim() === '对话')",
);
await evaluate(panel, `document.querySelectorAll('.rail-item')[${chatIndex}].click(); true`);
await sleep(1800);
const away = await evaluate(
  panel,
  `(() => {
     const stage = document.querySelector('#music-stage');
     const frame = document.querySelector('#music-stage .music-frame');
     return {
       hidden: stage ? getComputedStyle(stage).display === 'none' : null,
       playing: frame ? frame.contentWindow.__aura.state().playing : null,
     };
   })()`,
);
check(
  "切到别的屏，播放器只是藏起来（没有被拆掉）",
  away.hidden === true && away.playing === true,
  `hidden=${away.hidden} playing=${away.playing}`,
);

await evaluate(panel, `document.querySelectorAll('.rail-item')[${navIndex}].click(); true`);
await sleep(1200);
const afterSwitch = await evaluate(
  panel,
  `(() => {
     const frames = document.querySelectorAll('#music-stage .music-frame');
     const s = frames[0] ? frames[0].contentWindow.__aura.state() : null;
     return { count: frames.length, playing: s ? s.playing : null, time: s ? s.time : null, track: s ? s.track : null };
   })()`,
);
check(
  "切回来还在放同一首（播放器被复用，不是重建）",
  afterSwitch.count === 1 &&
    afterSwitch.playing === true &&
    afterSwitch.time > beforeSwitch.time &&
    afterSwitch.track === beforeSwitch.track,
  JSON.stringify({ before: beforeSwitch.time, after: afterSwitch }),
);
await shot(panel, "ts-08-panel-keepalive");

/* ----------------------------------------------------------- 离线单文件 */

if (!existsSync(STANDALONE)) {
  console.log(`SKIP  离线单文件版（没找到 ${STANDALONE}，用 BUTLER_STANDALONE=... 指定）`);
} else {
const { cdp: offline } = await newPage(`file://${STANDALONE}`);
await offline.send("Emulation.setDeviceMetricsOverride", {
  width: 1280,
  height: 820,
  deviceScaleFactor: 1,
  mobile: false,
});
await waitFor(offline, "!!window.__aura", 8000, "离线版启动");
const offlineState = await evaluate(offline, "__aura.state()");
const offlineCta = await evaluate(offline, "document.querySelector('.empty .btn')?.textContent || ''");
check("离线单文件版进入 local 模式", offlineState.mode === "local", JSON.stringify(offlineState));
check("离线版给出「选择音乐文件」入口", offlineCta.includes("选择"), offlineCta);

// 单文件版连回本机 Butler：这一步才证明「file:// 能被当客户端用」
await click(offline, "#btn-connect");
await sleep(600);
const filled = await evaluate(
  offline,
  `(() => {
     const inputs = [...document.querySelectorAll('.sheet-card input')];
     if (inputs.length < 2) return 'no-form';
     inputs[0].value = ${JSON.stringify(APP)};
     inputs[0].dispatchEvent(new Event('input', { bubbles: true }));
     inputs[1].value = ${JSON.stringify(TOKEN)};
     inputs[1].dispatchEvent(new Event('input', { bubbles: true }));
     return 'ok';
   })()`,
);
check("离线版弹出连接表单", filled === "ok", String(filled));
await click(offline, ".sheet-card .btn");
await waitFor(
  offline,
  "__aura.state().mode === 'server' && __aura.state().library === 8",
  12000,
  "单文件版连上 Butler",
);
const connected = await evaluate(offline, "__aura.state()");
check("连上后读到服务端曲库", connected.library === 8, JSON.stringify(connected));
await shot(offline, "ts-06-standalone-connected");

await click(offline, "#list .row", 0);
await sleep(1600);
const remote = await evaluate(offline, "__aura.state()");
check(
  "连上后能播服务端的歌（跨域流）",
  remote.playing === true && remote.track !== null && remote.duration > 30,
  JSON.stringify(remote),
);
await shot(offline, "ts-07-standalone-playing");
}

/* ----------------------------------------------------------- 收尾 */

const failed = results.filter((item) => !item.ok);
console.log(`\n${results.length - failed.length}/${results.length} 通过`);
if (failed.length) {
  console.log("失败项：" + failed.map((item) => item.name).join(" / "));
  process.exit(1);
}
process.exit(0);
