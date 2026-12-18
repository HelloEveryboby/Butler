"use strict";
/**
 * Butler Translate · content script
 *
 * 做「沉浸式」的那三件事：**段落级就地对照**、**滚动到哪翻到哪**、**原文不丢、排版不变**。
 *
 * 流程：
 *   扫描块级节点 → IntersectionObserver 等它进视口 → 组成批次（≤ maxBatchChars）
 *   → 交给后台转发给本地 Butler 后端（带缓存/术语表/文档上下文）
 *   → 原文包进 .butler-tr-original，译文作为 .butler-tr 追加在后面
 *
 * 几条硬规则：
 *   - `<pre>/<code>/<textarea>/[translate=no]/[contenteditable]` 一律不碰；
 *   - 段内 `<a>/<code>/<img>` 等内联元素先用 `⟦n⟧` 占位，译文回来后按序还原，
 *     占位被模型吃掉就退化成纯文本，绝不把 HTML 弄坏；
 *   - 译文与原文相同（后端可信度门禁判定没真翻）时宁可不插，也不糊一层废话。
 */
(() => {
    if (window.__butlerTranslateInjected)
        return;
    window.__butlerTranslateInjected = true;
    // 整页翻译时也不碰的容器；智能模式下还会把范围收窄到正文
    const LAYOUT_SKIP = "nav,aside,footer,form,[role='navigation'],[role='complementary'],[aria-hidden='true']";
    const BLOCK = "p,li,h1,h2,h3,h4,h5,h6,td,th,dd,dt,blockquote,figcaption,summary";
    const SKIP = "pre,code,kbd,samp,textarea,input,select,option,script,style,noscript,svg,math," +
        '[translate="no"],[contenteditable="true"],[data-butler-skip],.butler-tr,.butler-tr-original';
    const KEEP_INLINE = "a,code,kbd,samp,var,br,img,button,svg";
    let settings = { ...ButlerShared.DEFAULT_SETTINGS };
    let running = false;
    let port = null;
    let rpcSeq = 0;
    const rpcWaiters = new Map();
    const queue = [];
    let inflight = false;
    const stats = { seen: 0, done: 0, failed: 0 };
    let lastMouse = { x: 0, y: 0 };
    /** 当前翻译范围：智能模式收窄到正文容器，整页模式就是 body */
    let activeRoot = null;
    let bubble = null;
    const io = typeof IntersectionObserver === "function"
        ? new IntersectionObserver(onIntersect, { rootMargin: "600px 0px" })
        : null;
    // ── 设置 ──
    chrome.storage.onChanged.addListener((changes, area) => {
        if (area !== "sync")
            return;
        let touched = false;
        for (const key of Object.keys(changes)) {
            if (!(key in ButlerShared.DEFAULT_SETTINGS))
                continue;
            settings[key] = changes[key].newValue;
            touched = true;
        }
        if (!touched)
            return;
        const scopeChange = changes.scope;
        const scopeChanged = Boolean(scopeChange) && scopeChange.newValue !== scopeChange.oldValue;
        applyMode();
        if (settings.mode === "off") {
            stop();
        }
        else if (scopeChanged) {
            stop();
            start();
        }
        else if (!running) {
            start();
        }
    });
    // ── 与后台的 RPC ──
    function ensurePort() {
        if (port)
            return port;
        const opened = chrome.runtime.connect({ name: "butler-translate" });
        opened.onMessage.addListener((message) => {
            if (!message || message.type !== "rpc-result")
                return;
            const waiter = rpcWaiters.get(message.id);
            if (!waiter)
                return;
            rpcWaiters.delete(message.id);
            if (message.ok)
                waiter.resolve(message.data);
            else
                waiter.reject(new Error(message.error || "翻译失败"));
        });
        opened.onDisconnect.addListener(() => {
            port = null;
            for (const waiter of rpcWaiters.values())
                waiter.reject(new Error("后台连接已断开"));
            rpcWaiters.clear();
        });
        port = opened;
        return opened;
    }
    function rpc(action, payload) {
        return new Promise((resolve, reject) => {
            const id = `c-${Date.now()}-${++rpcSeq}`;
            rpcWaiters.set(id, { resolve: resolve, reject });
            try {
                const request = { type: "rpc", id, action, payload };
                ensurePort().postMessage(request);
            }
            catch (error) {
                rpcWaiters.delete(id);
                reject(error instanceof Error ? error : new Error(String(error)));
            }
        });
    }
    // ── 模式 ──
    function applyMode() {
        const root = document.documentElement;
        root.classList.toggle("butler-tr-on", settings.mode !== "off");
        root.classList.toggle("butler-tr-only", settings.mode === "translated");
        root.classList.toggle("butler-tr-hover", settings.mode !== "off" && settings.displayMode === "hover");
        for (const name of ButlerShared.STYLE_NAMES) {
            root.classList.toggle(`butler-style-${name}`, settings.style === name);
        }
        const scale = Number(settings.fontScale) || 1;
        root.style.setProperty("--butler-tr-scale", String(Math.min(1.5, Math.max(0.8, scale))));
    }
    function reportProgress() {
        try {
            const message = {
                type: "progress",
                done: stats.done,
                total: stats.seen,
            };
            chrome.runtime.sendMessage(message);
        }
        catch {
            /* 后台没醒也不影响翻译 */
        }
    }
    // ── 候选节点 ──
    function isCandidate(el) {
        if (!el || !el.isConnected)
            return false;
        if (el.dataset.butlerDone || el.dataset.butlerSeen || el.dataset.butlerSynth)
            return false;
        if (el.closest(SKIP) || el.closest(LAYOUT_SKIP))
            return false;
        if (activeRoot && !activeRoot.contains(el))
            return false;
        const text = (el.textContent || "").replace(/\s+/g, " ").trim();
        if (text.length < Math.max(1, Number(settings.minChars) || 1))
            return false;
        // 只要「叶子块」：块里还套着块就交给里层，避免父子重复翻译
        if (el.querySelector(BLOCK))
            return false;
        // 整篇文章塞在一个单元格里、靠 <br> 分段：一次甩几万字给模型没意义，交给切段兜底
        if (text.length > Number(settings.maxBatchChars) * 4 && el.querySelector("br"))
            return false;
        return true;
    }
    function observe(el) {
        el.dataset.butlerSeen = "1";
        stats.seen += 1;
        if (io)
            io.observe(el);
        else
            enqueue(el);
    }
    function scan(root) {
        if (!root || !root.querySelectorAll)
            return;
        if (root instanceof HTMLElement && root.matches(BLOCK) && isCandidate(root)) {
            observe(root);
        }
        let found = 0;
        root.querySelectorAll(BLOCK).forEach((el) => {
            if (!isCandidate(el))
                return;
            found += 1;
            observe(el);
        });
        // div 布局的站点（新闻、博客、文档）：一个块都没有时，退一步找「纯内联的 div」
        if (found === 0) {
            let budget = 400;
            root.querySelectorAll("div,section,article").forEach((el) => {
                if (budget <= 0)
                    return;
                if (!isCandidate(el))
                    return;
                if (el.querySelector("div,section,article"))
                    return;
                budget -= 1;
                observe(el);
            });
        }
        // 常规扫描之外再兜一层：<br> 排版的纯文本页（有块但整篇挤在一个单元格里也常见）
        synthesizeRuns(root);
        reportProgress();
    }
    function onIntersect(entries) {
        for (const entry of entries) {
            if (!entry.isIntersecting)
                continue;
            if (io)
                io.unobserve(entry.target);
            enqueue(entry.target);
        }
    }
    let drainTimer = 0;
    function enqueue(el) {
        if (!el || !el.isConnected || el.dataset.butlerDone || el.dataset.butlerQueued)
            return;
        el.dataset.butlerQueued = "1";
        queue.push(el);
        // 攒一小会儿再发：同一屏的段落一次请求搞定，少打几轮模型
        clearTimeout(drainTimer);
        drainTimer = window.setTimeout(() => void drain(), 80);
    }
    // ── 纯文本 / <br> 排版的老站点兜底 ──
    // Paul Graham 这类页面把整篇文章塞在一个 <td> 里，用 <br><br> 分段，一个块级元素都没有；
    // 常规扫描找不到「叶子块」，这里把每段文本按 <br> 切出来包成块级 run，再走同一条渲染链路。
    const SYNTH_MAX_RUNS = 300;
    function isBlockish(el) {
        const display = getComputedStyle(el).display;
        return !["inline", "inline-block", "inline-flex", "inline-grid", "contents", "none"].includes(display);
    }
    function synthesizeRuns(root) {
        if (!root)
            return 0;
        const containers = [];
        if (root instanceof Element && isBlockish(root))
            containers.push(root);
        root.querySelectorAll("*").forEach((el) => {
            if (containers.length < 3000)
                containers.push(el);
        });
        const dbg = document.documentElement.dataset.butlerDebug === "1";
        let skipped = { seen: 0, child: 0, noText: 0, short: 0 };
        let made = 0;
        for (const candidate of containers) {
            if (made >= SYNTH_MAX_RUNS)
                break;
            if (!(candidate instanceof HTMLElement))
                continue;
            if (candidate.dataset.butlerSynth ||
                candidate.dataset.butlerSeen ||
                candidate.dataset.butlerQueued ||
                candidate.dataset.butlerDone) {
                skipped.seen += 1;
                continue;
            }
            if (candidate.closest(SKIP) || candidate.closest(LAYOUT_SKIP))
                continue;
            const seenAncestor = candidate.parentElement?.closest("[data-butler-seen],[data-butler-queued],[data-butler-done]");
            if (seenAncestor)
                continue;
            const children = [...candidate.childNodes];
            const hasBreak = children.some((node) => node.nodeName === "BR");
            // 老站点爱把整篇塞进 <font>，<br> 在里面：这类内联容器也允许切段（译文放进去照样继承字号）
            if (!hasBreak && !isBlockish(candidate))
                continue;
            const hasText = children.some((node) => node.nodeType === Node.TEXT_NODE && (node.textContent || "").trim().length > 40);
            if (!hasBreak && !hasText) {
                skipped.noText += 1;
                continue;
            }
            // 按 <br> 与块级子元素切段；块级子元素原样留着，它自己会被常规扫描处理
            const runs = [[]];
            for (const node of children) {
                if (node.nodeName === "BR") {
                    runs.push([]);
                    continue;
                }
                if (node.nodeType === Node.ELEMENT_NODE && isBlockish(node)) {
                    runs.push([]);
                    continue;
                }
                runs[runs.length - 1].push(node);
            }
            let wrapped = 0;
            for (const run of runs) {
                if (made >= SYNTH_MAX_RUNS)
                    break;
                const text = run
                    .map((node) => node.textContent || "")
                    .join("")
                    .replace(/\s+/g, " ")
                    .trim();
                if (text.length < Math.max(20, (Number(settings.minChars) || 8) * 2)) {
                    skipped.short += 1;
                    continue;
                }
                // 一个 run 里塞着整篇文章（内联元素包着 <br>）：别整段吞，留给里层容器自己切
                if (text.length > Math.max(Number(settings.maxBatchChars) * 4, 2000)) {
                    skipped.child += 1;
                    continue;
                }
                const first = run.find((node) => node.parentNode === candidate);
                if (!first)
                    continue;
                const wrapper = document.createElement("span");
                wrapper.className = "butler-tr-run";
                wrapper.dataset.butlerRun = "1";
                candidate.insertBefore(wrapper, first);
                run.forEach((node) => {
                    if (node.parentNode === candidate)
                        wrapper.appendChild(node);
                });
                observe(wrapper);
                made += 1;
                wrapped += 1;
            }
            if (wrapped) {
                candidate.dataset.butlerSynth = "1";
                if (window.__butlerDbg) {
                    console.debug("[butler-dbg] synth", candidate.tagName, "runs=", wrapped);
                }
            }
        }
        if (dbg)
            console.debug("[butler-dbg] synth", made, "runs", JSON.stringify(skipped), "containers", containers.length);
        return made;
    }
    // ── 内联保护：⟦n⟧ 占位 ──
    function escapeHtml(text) {
        return text.replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch]);
    }
    function serialize(el) {
        const clone = el.cloneNode(true);
        const tokens = [];
        clone.querySelectorAll(KEEP_INLINE).forEach((node) => {
            const index = tokens.length;
            tokens.push(node.outerHTML);
            node.replaceWith(document.createTextNode(`⟦${index}⟧`));
        });
        const text = (clone.textContent || "").replace(/\s+/g, " ").trim();
        return { text, tokens };
    }
    function restoreInline(text, tokens) {
        if (!tokens.length)
            return null;
        const used = [...text.matchAll(/⟦(\d+)⟧/g)].map((match) => Number(match[1]));
        if (used.some((index) => index >= tokens.length))
            return null; // 占位被吃掉 → 退回纯文本
        return escapeHtml(text).replace(/⟦(\d+)⟧/g, (_match, index) => tokens[Number(index)]);
    }
    // ── 渲染 ──
    function wrapOriginal(el) {
        const existing = el.querySelector(":scope > .butler-tr-original");
        if (existing)
            return existing;
        const holder = document.createElement("span");
        holder.className = "butler-tr-original";
        while (el.firstChild)
            holder.appendChild(el.firstChild);
        el.appendChild(holder);
        return holder;
    }
    function render(el, translated) {
        if (!el.isConnected || el.dataset.butlerDone)
            return;
        const text = String(translated || "").trim();
        if (!text)
            return;
        if (text === (el.textContent || "").replace(/\s+/g, " ").trim()) {
            // 后端可信度门禁判定「没真翻」，不糊一层重复文本
            el.dataset.butlerFailed = "1";
            return;
        }
        wrapOriginal(el);
        const node = document.createElement("div");
        node.className = "butler-tr";
        node.setAttribute("data-butler-tr", "1");
        node.setAttribute("lang", settings.target);
        const html = restoreInline(text, el.__butlerTokens || []);
        if (html === null)
            node.textContent = text;
        else
            node.innerHTML = html;
        el.appendChild(node);
        el.dataset.butlerDone = "1";
        el.removeAttribute("data-butler-queued");
    }
    // ── 批次 ──
    async function drain() {
        if (inflight || !running)
            return;
        inflight = true;
        try {
            while (queue.length && running) {
                const batch = [];
                let size = 0;
                while (queue.length && batch.length < 10) {
                    const el = queue[0];
                    if (!el.isConnected || el.dataset.butlerDone) {
                        queue.shift();
                        continue;
                    }
                    const { text, tokens } = serialize(el);
                    if (!text) {
                        queue.shift();
                        continue;
                    }
                    const cost = text.length + tokens.join("").length / 4;
                    if (size + cost > Number(settings.maxBatchChars) && batch.length)
                        break;
                    queue.shift();
                    el.__butlerTokens = tokens;
                    batch.push({ el, text });
                    size += cost;
                }
                if (!batch.length)
                    continue;
                try {
                    const payload = {
                        texts: batch.map((item) => item.text),
                        to: settings.target,
                        from: "auto",
                    };
                    const data = await rpc("translate.batch", payload);
                    const translations = data?.translations || [];
                    batch.forEach((item, index) => render(item.el, translations[index]));
                    stats.done += batch.length;
                }
                catch (error) {
                    stats.failed += batch.length;
                    console.warn("[butler-translate] 批次失败：", error);
                    batch.forEach((item) => {
                        delete item.el.dataset.butlerQueued;
                        item.el.dataset.butlerFailed = "1";
                    });
                }
                reportProgress();
            }
        }
        finally {
            inflight = false;
        }
    }
    // ── 文档上下文：一次调用抽出术语，后面所有批次都吃这套译名 ──
    function seedContext() {
        if (!settings.context)
            return;
        const payload = {
            text: `${document.title}\n\n${(document.body.innerText || "").slice(0, 1500)}`,
            to: settings.target,
        };
        rpc("translate.begin", payload).catch(() => {
            /* 上下文建不起来也不影响翻译 */
        });
    }
    // ── 增删改：SPA 也要跟得上 ──
    let scanTimer = 0;
    const pendingRoots = new Set();
    const mo = new MutationObserver((records) => {
        if (!running)
            return;
        for (const record of records) {
            record.addedNodes.forEach((node) => {
                if (node.nodeType === Node.ELEMENT_NODE)
                    pendingRoots.add(node);
            });
        }
        if (!pendingRoots.size)
            return;
        clearTimeout(scanTimer);
        scanTimer = window.setTimeout(() => {
            const roots = [...pendingRoots];
            pendingRoots.clear();
            roots.forEach((root) => scan(root));
        }, 400);
    });
    // ── 开关 ──
    /** 正文识别：优先 article/main 等语义容器，取文本最长的那个；太短就退回整页。 */
    function pickContentRoot() {
        if (settings.scope === "page")
            return document.body;
        const selectors = [
            "article",
            "main",
            "[role='main']",
            "#content",
            "#main",
            ".post",
            ".article",
            ".markdown-body",
            ".entry-content",
        ];
        let best = null;
        let bestLen = 0;
        for (const selector of selectors) {
            document.querySelectorAll(selector).forEach((el) => {
                if (el.closest("nav,aside,footer"))
                    return;
                const len = (el.innerText || "").length;
                if (len > bestLen) {
                    best = el;
                    bestLen = len;
                }
            });
        }
        return best && bestLen >= 300 ? best : document.body;
    }
    function start() {
        if (running)
            return;
        running = true;
        applyMode();
        if (settings.mode === "off")
            return;
        if (settings.context)
            seedContext();
        activeRoot = pickContentRoot();
        scan(activeRoot);
        mo.observe(document.body, { childList: true, subtree: true });
    }
    function stop() {
        running = false;
        queue.length = 0;
        if (io)
            io.disconnect();
        mo.disconnect();
        applyMode();
    }
    // ── 悬停看原文（仅译文模式下） ──
    let peekTimer = 0;
    function clearPeek() {
        document
            .querySelectorAll(".butler-tr-peek")
            .forEach((el) => el.classList.remove("butler-tr-peek"));
    }
    document.addEventListener("mouseover", (event) => {
        const node = event.target instanceof Element ? event.target.closest(".butler-tr") : null;
        if (!node) {
            clearPeek(); // 鼠标离开译文就把「偷看原文」收回去，别留残影
            return;
        }
        clearPeek();
        // 「偷看原文」只在仅译文模式下有意义；布局抖动时鼠标可能落在别的块上，1.5s 自动收回
        if (settings.mode !== "translated")
            return;
        const host = node.parentElement;
        const original = host && host.querySelector(":scope > .butler-tr-original");
        if (!original)
            return;
        original.classList.add("butler-tr-peek");
        clearTimeout(peekTimer);
        peekTimer = window.setTimeout(clearPeek, 1500);
    }, true);
    document.addEventListener("mouseout", (event) => {
        const node = event.target instanceof Element ? event.target.closest(".butler-tr") : null;
        if (!node)
            return;
        const host = node.parentElement;
        const original = host && host.querySelector(":scope > .butler-tr-original");
        if (original)
            original.classList.remove("butler-tr-peek");
    }, true);
    // ── 划词翻译的小气泡 ──
    document.addEventListener("mouseup", () => {
        const selection = window.getSelection();
        if (selection && selection.rangeCount) {
            const rect = selection.getRangeAt(0).getBoundingClientRect();
            if (rect && rect.width)
                lastMouse = { x: rect.left, y: rect.bottom + window.scrollY };
        }
    });
    function hideBubble() {
        if (bubble && bubble.parentElement)
            bubble.remove();
        bubble = null;
    }
    function speak(text) {
        try {
            const utterance = new SpeechSynthesisUtterance(text);
            utterance.lang = document.documentElement.lang || "";
            utterance.rate = 0.95;
            speechSynthesis.cancel();
            speechSynthesis.speak(utterance);
        }
        catch (error) {
            console.warn("[butler-translate] 发音失败", error);
        }
    }
    function showBubble(text, sourceText) {
        hideBubble();
        const node = document.createElement("div");
        node.className = "butler-tr-bubble";
        const body = document.createElement("div");
        body.className = "butler-tr-bubble-text";
        body.textContent = text;
        node.appendChild(body);
        if (sourceText) {
            const speakButton = document.createElement("button");
            speakButton.className = "butler-tr-bubble-speak";
            speakButton.type = "button";
            speakButton.title = "朗读原文";
            speakButton.textContent = "🔊";
            speakButton.addEventListener("click", (event) => {
                event.stopPropagation();
                speak(sourceText);
            });
            node.appendChild(speakButton);
        }
        node.style.left = `${Math.max(8, lastMouse.x)}px`;
        node.style.top = `${lastMouse.y + 8}px`;
        document.body.appendChild(node);
        bubble = node;
        window.setTimeout(hideBubble, 12000);
        node.addEventListener("click", hideBubble);
    }
    // ── 输入框翻译：连按 3 次空格 ──
    let spaceStreak = { count: 0, at: 0 };
    function isEditable(el) {
        if (!(el instanceof HTMLElement))
            return false;
        if (el.isContentEditable)
            return true;
        if (el.tagName === "TEXTAREA")
            return true;
        if (el.tagName === "INPUT") {
            const type = (el.type || "text").toLowerCase();
            return ["text", "search", "url", "email", "tel", ""].includes(type);
        }
        return false;
    }
    async function translateInput(el) {
        const editable = el.isContentEditable;
        const raw = editable ? el.innerText : el.value;
        const text = String(raw || "").trim();
        if (!text)
            return;
        try {
            const payload = { text, to: settings.target, from: "auto" };
            const data = await rpc("translate.text", payload);
            const translated = String(data?.translated || "");
            if (!translated)
                return;
            if (editable) {
                el.innerText = translated;
            }
            else {
                // 走原生 setter，页面框架（React/Vue）才认这次赋值
                const input = el;
                const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")?.set;
                if (setter)
                    setter.call(input, translated);
                else
                    input.value = translated;
            }
            el.dispatchEvent(new Event("input", { bubbles: true }));
        }
        catch (error) {
            console.warn("[butler-translate] 输入框翻译失败：", error);
        }
    }
    document.addEventListener("keydown", (event) => {
        if (event.key !== " " || event.isComposing)
            return;
        if (!isEditable(event.target))
            return;
        const now = Date.now();
        spaceStreak =
            now - spaceStreak.at < 700
                ? { count: spaceStreak.count + 1, at: now }
                : { count: 1, at: now };
        if (spaceStreak.count < 3)
            return;
        spaceStreak = { count: 0, at: 0 };
        event.preventDefault();
        void translateInput(event.target);
    }, true);
    // ── 与弹窗 / 后台的对话 ──
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
        if (!message)
            return;
        if (message.type === "butler-status") {
            const status = {
                running,
                mode: settings.mode,
                stats,
                supported: true,
            };
            sendResponse(status);
            return true;
        }
        if (message.type === "butler-start") {
            settings.mode = settings.mode === "off" ? "bilingual" : settings.mode;
            start();
            sendResponse({ ok: true });
            return true;
        }
        if (message.type === "butler-stop") {
            stop();
            sendResponse({ ok: true });
            return true;
        }
        if (message.type === "butler-selection-result") {
            if (message.error)
                showBubble(`翻译失败：${message.error}`);
            else
                showBubble(message.translated || "（空）", message.source || "");
            return true;
        }
        return undefined;
    });
    // ── 启动 ──
    function looksChinese() {
        const sample = (document.body.innerText || "").slice(0, 1200);
        if (!sample.trim())
            return false;
        const cjk = (sample.match(/[\u4e00-\u9fff]/g) || []).length;
        return cjk / sample.length > 0.3;
    }
    ButlerShared.loadSettings().then((loaded) => {
        settings = loaded;
        applyMode();
        const pageLang = (document.documentElement.lang || "").toLowerCase();
        const target = settings.target.toLowerCase();
        const sameLang = target.startsWith("zh") && (pageLang.startsWith("zh") || looksChinese());
        if (settings.mode !== "off" && settings.auto && !sameLang)
            start();
    });
})();
