"use strict";
/**
 * Butler Translate · content script
 *
 * 做「沉浸式」的那三件事：**段落级就地对照**、**滚动到哪翻到哪**、**原文不丢、排版不变**。
 *
 * 流程：
 *   扫描块级节点（含开放 Shadow DOM 与 iframe）→ IntersectionObserver 等它进视口
 *   → 组成批次（≤ maxBatchChars）→ 交给后台转发给本地 Butler 后端（带缓存/术语表/文档上下文）
 *   → 原文包进 .butler-tr-original，译文作为 .butler-tr 插在原文下方/上方
 *
 * 几条硬规则：
 *   - `<pre>/<code>/<textarea>/[translate=no]/[contenteditable]` 一律不碰；
 *   - 段内 `<a>/<code>/<img>` 等内联元素先用 `⟦n⟧` 占位，译文回来后按序还原，
 *     占位被模型吃掉就退化成纯文本，绝不把 HTML 弄坏；
 *   - 译文与原文相同（后端可信度门禁判定没真翻）时宁可不插，也不糊一层废话；
 *   - 已是目标语言的段落不送翻；网站规则 `never` 时整页不动作。
 *
 * 沉浸式交互（与沉浸式翻译对齐）：
 *   - 18 种译文样式、译文上/下位置、悬停显示当前段、模糊学习模式；
 *   - 划词即译气泡（朗读 / 复制 / 固定）；
 *   - 输入框连按 3 次空格翻译（替换 / 保留原文双语）；
 *   - 按住 Alt 悬停段落即时译文（无需开启整页翻译）；
 *   - 页面浮球一键开关；自定义 CSS。
 */
(() => {
    if (window.__butlerTranslateInjected)
        return;
    window.__butlerTranslateInjected = true;
    const IS_TOP = window.top === window.self;
    // 整页翻译时也不碰的容器；智能模式下还会把范围收窄到正文
    const LAYOUT_SKIP = "nav,aside,footer,form,[role='navigation'],[role='complementary'],[aria-hidden='true']";
    const BLOCK = "p,li,h1,h2,h3,h4,h5,h6,td,th,dd,dt,blockquote,figcaption,summary";
    const SKIP = "pre,code,kbd,samp,textarea,input,select,option,script,style,noscript,svg,math," +
        '[translate="no"],[contenteditable="true"],[data-butler-skip],.butler-tr,.butler-tr-original,.butler-tr-run';
    const KEEP_INLINE = "a,code,kbd,samp,var,br,img,button,svg";
    let settings = { ...ButlerShared.DEFAULT_SETTINGS };
    let siteRule = null;
    /** 网站规则给本页定的起始模式；用户手动切换后清空 */
    let ruleStartMode = null;
    let running = false;
    let port = null;
    let rpcSeq = 0;
    const rpcWaiters = new Map();
    const queue = [];
    let inflight = false;
    const stats = { seen: 0, done: 0, failed: 0 };
    let lastPointer = { x: 0, y: 0 };
    /** 当前翻译范围：智能模式收窄到正文容器，整页模式就是 body */
    let activeRoot = null;
    let bubble = null;
    let ball = null;
    let customStyle = null;
    const io = typeof IntersectionObserver === "function"
        ? new IntersectionObserver(onIntersect, { rootMargin: "600px 0px" })
        : null;
    // ── 站点规则 ──
    function isDisabledSite() {
        return siteRule?.action === "never";
    }
    function effectiveMode() {
        if (isDisabledSite())
            return "off";
        return ruleStartMode ?? settings.mode;
    }
    function applyRuleStart() {
        const rule = siteRule;
        if (!rule) {
            ruleStartMode = null;
            return;
        }
        if (rule.action === "never") {
            ruleStartMode = "off";
        }
        else if (rule.action === "bilingual" || rule.action === "translated") {
            ruleStartMode = rule.action;
        }
        else if (rule.action === "auto" && settings.mode === "off") {
            ruleStartMode = "bilingual";
        }
        else {
            ruleStartMode = null;
        }
    }
    function refreshRule() {
        siteRule = ButlerShared.matchSiteRule(settings.siteRules, location.href);
        applyRuleStart();
    }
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
        if (changes.siteRules || changes.auto) {
            refreshRule();
        }
        // 用户主动切了模式：清掉网站规则给的起始模式覆盖
        if (changes.mode) {
            const modeChange = changes.mode;
            if (modeChange.newValue !== modeChange.oldValue)
                ruleStartMode = settings.mode;
        }
        applyMode();
        syncCustomCss();
        syncFloatingBall();
        applyPosition();
        if (changes.inputFloat && !settings.inputFloat)
            closeInputFloat();
        const scopeChanged = Boolean(changes.scope) && changes.scope.newValue !== changes.scope.oldValue;
        if (effectiveMode() === "off") {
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
    // ── 模式 / 样式 ──
    function applyMode() {
        const root = document.documentElement;
        const mode = effectiveMode();
        root.classList.toggle("butler-tr-on", mode !== "off");
        root.classList.toggle("butler-tr-only", mode === "translated");
        root.classList.toggle("butler-tr-hover", mode !== "off" && settings.displayMode === "hover");
        root.classList.toggle("butler-tr-above", settings.position === "above");
        for (const name of ButlerShared.STYLE_NAMES) {
            root.classList.toggle(`butler-style-${name}`, settings.style === name);
        }
        const scale = Number(settings.fontScale) || 1;
        root.style.setProperty("--butler-tr-scale", String(Math.min(1.5, Math.max(0.8, scale))));
        if (ball)
            ball.classList.toggle("active", mode !== "off");
    }
    function applyPosition() {
        const above = settings.position === "above";
        document
            .querySelectorAll("[data-butler-done]")
            .forEach((host) => {
            const tr = host.querySelector(":scope > .butler-tr:not(.butler-tr-preview)");
            const orig = host.querySelector(":scope > .butler-tr-original");
            if (!tr || !orig)
                return;
            if (above && tr.nextElementSibling === orig) {
                host.insertBefore(tr, orig);
            }
            else if (!above && tr.previousElementSibling === orig) {
                host.appendChild(tr);
            }
        });
    }
    // ── 自定义 CSS ──
    function syncCustomCss() {
        const css = String(settings.customCss || "");
        if (!css.trim()) {
            if (customStyle) {
                customStyle.remove();
                customStyle = null;
            }
            return;
        }
        if (!customStyle) {
            customStyle = document.createElement("style");
            customStyle.id = "butler-custom-css";
            (document.head || document.documentElement).appendChild(customStyle);
        }
        customStyle.textContent = css;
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
        if (settings.excludeSelectors) {
            try {
                if (el.matches(settings.excludeSelectors) || el.closest(settings.excludeSelectors))
                    return false;
            }
            catch {
                /* 用户写的选择器不合法就当没写 */
            }
        }
        if (activeRoot) {
            const inDoc = el.getRootNode() === document;
            if (inDoc && !activeRoot.contains(el))
                return false;
        }
        const text = (el.textContent || "").replace(/\s+/g, " ").trim();
        if (text.length < Math.max(1, Number(settings.minChars) || 1))
            return false;
        if (ButlerShared.looksLikeTargetLang(text, settings.target))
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
    // ── 开放 Shadow DOM 支持 ──
    const watchedRoots = new WeakSet();
    const pendingShadowScan = [];
    let shadowScanTimer = 0;
    function watchShadow(root) {
        if (watchedRoots.has(root))
            return;
        watchedRoots.add(root);
        mo.observe(root, { childList: true, subtree: true });
        pendingShadowScan.push(root);
        if (!shadowScanTimer) {
            shadowScanTimer = window.setTimeout(() => {
                shadowScanTimer = 0;
                const roots = pendingShadowScan.splice(0);
                if (running)
                    roots.forEach((r) => scan(r));
            }, 30);
        }
    }
    /** 递归查询（含开放 ShadowRoot），顺带为发现的 ShadowRoot 挂上 MutationObserver。 */
    function deepQuery(root, selector, out = []) {
        root.querySelectorAll(selector).forEach((el) => out.push(el));
        root.querySelectorAll("*").forEach((el) => {
            const shadow = el.shadowRoot;
            if (shadow) {
                watchShadow(shadow);
                deepQuery(shadow, selector, out);
            }
        });
        return out;
    }
    function scan(root) {
        if (!root)
            return;
        if (root instanceof HTMLElement && root.matches(BLOCK) && isCandidate(root)) {
            observe(root);
        }
        let found = 0;
        for (const el of deepQuery(root, BLOCK)) {
            if (!isCandidate(el))
                continue;
            found += 1;
            observe(el);
        }
        // div 布局的站点（新闻、博客、文档）：一个块都没有时，退一步找「纯内联的 div」
        if (found === 0) {
            let budget = 400;
            for (const el of deepQuery(root, "div,section,article")) {
                if (budget <= 0)
                    break;
                if (!isCandidate(el))
                    continue;
                if (el.querySelector("div,section,article"))
                    continue;
                budget -= 1;
                observe(el);
            }
        }
        // 常规扫描之外再兜一层：<br> 排版的纯文本页（有块但整篇挤在一个单元格里也常见）
        if (!(root instanceof ShadowRoot))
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
        const skipped = { seen: 0, child: 0, noText: 0, short: 0 };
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
        if (dbg) {
            console.debug("[butler-dbg] synth", made, "runs", JSON.stringify(skipped), "containers", containers.length);
        }
        return made;
    }
    // ── 内联保护：⟦n⟧ 占位 ──
    function escapeHtml(text) {
        return text.replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch]);
    }
    function serialize(el) {
        const tokens = [];
        let text = "";
        const walk = (node) => {
            if (node.nodeType === Node.TEXT_NODE) {
                text += node.textContent || "";
                return;
            }
            if (node.nodeType !== Node.ELEMENT_NODE)
                return;
            const element = node;
            if (element.classList && element.classList.contains("butler-tr"))
                return;
            const tag = element.tagName.toLowerCase();
            if (KEEP_INLINE.split(",").includes(tag)) {
                const index = tokens.length;
                tokens.push(element.outerHTML);
                text += `⟦${index}⟧`;
                return;
            }
            node.childNodes.forEach(walk);
        };
        el.childNodes.forEach(walk);
        return { text: text.replace(/\s+/g, " ").trim(), tokens };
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
    function buildTranslationNode(text, tokens, extraClass) {
        const node = document.createElement("div");
        node.className = extraClass ? `butler-tr ${extraClass}` : "butler-tr";
        node.setAttribute("data-butler-tr", "1");
        node.setAttribute("lang", settings.target);
        const html = restoreInline(text, tokens);
        if (html === null)
            node.textContent = text;
        else
            node.innerHTML = html;
        return node;
    }
    function placeTranslation(el, node) {
        const orig = el.querySelector(":scope > .butler-tr-original");
        if (settings.position === "above" && orig)
            el.insertBefore(node, orig);
        else
            el.appendChild(node);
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
        const node = buildTranslationNode(text, el.__butlerTokens || []);
        placeTranslation(el, node);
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
                if (node.nodeType === Node.ELEMENT_NODE) {
                    const el = node;
                    // 自己的译文节点、浮球、气泡不要触发回扫
                    if (el.classList && (el.classList.contains("butler-tr") || el.classList.contains("butler-float-ball")))
                        return;
                    pendingRoots.add(el);
                }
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
        if (effectiveMode() === "off") {
            applyMode();
            return;
        }
        running = true;
        applyMode();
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
    // ── 悬停：偷看原文（仅译文模式下） ──
    let peekTimer = 0;
    function clearPeek() {
        document
            .querySelectorAll(".butler-tr-peek")
            .forEach((el) => el.classList.remove("butler-tr-peek"));
    }
    // ── 悬停 + 按住 Alt：即时翻译当前段（无需整页开启） ──
    let altHeld = false;
    let hoverHost = null;
    let hoverPreview = null;
    let hoverTimer = 0;
    function clearHoverPreview() {
        if (hoverPreview)
            hoverPreview.remove();
        hoverPreview = null;
        hoverHost = null;
    }
    function hoverBlockFrom(target) {
        if (!(target instanceof Element))
            return null;
        const direct = target.closest(BLOCK);
        if (direct)
            return direct;
        // div 布局：取最内层「有文字且不含块级子节点」的容器
        let node = target;
        for (let depth = 0; node && depth < 6; depth += 1) {
            if (node.querySelector && !node.querySelector(BLOCK)) {
                if ((node.textContent || "").trim().length >= Math.max(4, settings.minChars))
                    return node;
            }
            node = node.parentElement;
        }
        return null;
    }
    function previewTranslate(el) {
        if (!el.isConnected || el.dataset.butlerDone || el.dataset.butlerHoverBusy)
            return;
        if (el.closest(SKIP) || el.closest(LAYOUT_SKIP))
            return;
        el.dataset.butlerHoverBusy = "1";
        const { text, tokens } = serialize(el);
        if (!text || ButlerShared.looksLikeTargetLang(text, settings.target)) {
            delete el.dataset.butlerHoverBusy;
            return;
        }
        const payload = { text, to: settings.target, from: "auto" };
        rpc("translate.text", payload)
            .then((data) => {
            delete el.dataset.butlerHoverBusy;
            if (!altHeld || !settings.hoverKey || !el.isConnected)
                return;
            const translated = String(data?.translated || "").trim();
            if (!translated || translated === text)
                return;
            clearHoverPreview();
            wrapOriginal(el);
            const node = buildTranslationNode(translated, tokens, "butler-tr-preview");
            el.appendChild(node);
            hoverPreview = node;
            hoverHost = el;
        })
            .catch(() => {
            delete el.dataset.butlerHoverBusy;
        });
    }
    document.addEventListener("mouseover", (event) => {
        const node = event.target instanceof Element ? event.target.closest(".butler-tr") : null;
        if (node) {
            clearPeek();
            // 「偷看原文」只在仅译文模式下有意义；布局抖动时鼠标可能落在别的块上，1.5s 自动收回
            if (effectiveMode() === "translated") {
                const host = node.parentElement;
                const original = host && host.querySelector(":scope > .butler-tr-original");
                if (original) {
                    original.classList.add("butler-tr-peek");
                    clearTimeout(peekTimer);
                    peekTimer = window.setTimeout(clearPeek, 1500);
                }
            }
            return;
        }
        clearPeek();
        if (!settings.hoverKey || !altHeld || isDisabledSite())
            return;
        const host = hoverBlockFrom(event.target);
        if (!host || host === hoverHost || host.dataset.butlerDone)
            return;
        clearTimeout(hoverTimer);
        hoverTimer = window.setTimeout(() => previewTranslate(host), 120);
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
    document.addEventListener("keydown", (event) => {
        if (event.key === "Alt")
            altHeld = true;
    }, true);
    document.addEventListener("keyup", (event) => {
        if (event.key === "Alt") {
            altHeld = false;
            clearTimeout(hoverTimer);
            clearHoverPreview();
        }
    }, true);
    window.addEventListener("blur", () => {
        altHeld = false;
        clearHoverPreview();
    });
    document.addEventListener("mouseup", () => {
        const selection = window.getSelection();
        if (selection && selection.rangeCount) {
            const rect = selection.getRangeAt(0).getBoundingClientRect();
            if (rect && rect.width)
                lastPointer = { x: rect.left, y: rect.bottom };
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
    function copyText(text) {
        try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                void navigator.clipboard.writeText(text);
            }
            else {
                const area = document.createElement("textarea");
                area.value = text;
                document.body.appendChild(area);
                area.select();
                document.execCommand("copy");
                area.remove();
            }
        }
        catch {
            /* 剪贴板不可用就静默 */
        }
    }
    function positionBubble(node, rect) {
        node.style.left = "0px";
        node.style.top = "0px";
        document.body.appendChild(node);
        const width = node.offsetWidth || 320;
        const height = node.offsetHeight || 80;
        const viewW = document.documentElement.clientWidth || window.innerWidth;
        const viewH = document.documentElement.clientHeight || window.innerHeight;
        const anchor = rect || {
            left: lastPointer.x,
            top: lastPointer.y,
            bottom: lastPointer.y,
            right: lastPointer.x,
            width: 0,
            height: 0,
        };
        const scrollX = window.scrollX || document.documentElement.scrollLeft || 0;
        const scrollY = window.scrollY || document.documentElement.scrollTop || 0;
        let left = anchor.left + scrollX;
        let top = anchor.bottom + scrollY + 8;
        if (anchor.bottom - scrollY + height + 16 > viewH) {
            top = anchor.top + scrollY - height - 8;
        }
        left = Math.max(8 + scrollX, Math.min(left, scrollX + viewW - width - 8));
        top = Math.max(8 + scrollY, top);
        node.style.left = `${left}px`;
        node.style.top = `${top}px`;
    }
    function showBubble(text, sourceText, options = {}) {
        hideBubble();
        const node = document.createElement("div");
        node.className = "butler-tr-bubble" + (options.pending ? " pending" : "");
        node.setAttribute("role", "dialog");
        node.setAttribute("aria-label", "Butler 划词翻译");
        if (sourceText) {
            const source = document.createElement("div");
            source.className = "butler-tr-bubble-source";
            source.textContent = sourceText.length > 280 ? `${sourceText.slice(0, 280)}…` : sourceText;
            node.appendChild(source);
        }
        const body = document.createElement("div");
        body.className = "butler-tr-bubble-text";
        body.textContent = text;
        node.appendChild(body);
        const tools = document.createElement("div");
        tools.className = "butler-tr-bubble-tools";
        const addButton = (label, title, onClick) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "butler-tr-bubble-btn";
            button.textContent = label;
            button.title = title;
            button.addEventListener("click", (event) => {
                event.stopPropagation();
                onClick();
            });
            tools.appendChild(button);
        };
        if (sourceText)
            addButton("🔊", "朗读原文", () => speak(sourceText));
        addButton("⧉", "复制译文", () => copyText(body.textContent || text));
        addButton("✕", "关闭", hideBubble);
        node.appendChild(tools);
        node.addEventListener("mousedown", (event) => event.stopPropagation());
        positionBubble(node, options.rect);
        bubble = node;
        if (!options.pending)
            window.setTimeout(() => {
                if (bubble === node)
                    hideBubble();
            }, 15000);
    }
    document.addEventListener("mousedown", (event) => {
        if (bubble && !(event.target instanceof Element && event.target.closest(".butler-tr-bubble"))) {
            hideBubble();
        }
        if (inputFloatPanel &&
            !(event.target instanceof Element && event.target.closest(".butler-input-float")) &&
            event.target !== inputFloatEl) {
            closeInputFloat();
        }
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            hideBubble();
            closeInputFloat();
        }
    });
    // 划词即译：选中就自动弹气泡（设置 selectionAuto 可关）
    let selectionTimer = 0;
    let lastSelection = "";
    document.addEventListener("mouseup", (event) => {
        if (!settings.selectionAuto || isDisabledSite())
            return;
        if (event.target instanceof Element && event.target.closest(".butler-tr-bubble"))
            return;
        clearTimeout(selectionTimer);
        selectionTimer = window.setTimeout(() => {
            const selection = window.getSelection();
            const text = (selection ? selection.toString() : "").trim();
            if (!text || text.length < 2 || text.length > 1500)
                return;
            if (text === lastSelection && bubble)
                return;
            if (selection && selection.anchorNode) {
                const anchorEl = selection.anchorNode.nodeType === Node.ELEMENT_NODE
                    ? selection.anchorNode
                    : selection.anchorNode.parentElement;
                if (anchorEl && (isEditable(anchorEl) || anchorEl.closest(".butler-tr-bubble")))
                    return;
            }
            let rect;
            try {
                const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
                rect = range ? range.getBoundingClientRect() : undefined;
            }
            catch {
                rect = undefined;
            }
            if (!rect || !rect.width)
                return;
            lastSelection = text;
            showBubble("翻译中…", text, { rect, pending: true });
            const payload = { text, to: settings.target, from: "auto" };
            rpc("translate.text", payload)
                .then((data) => {
                showBubble(String(data?.translated || "（空）"), text, { rect });
            })
                .catch((error) => {
                const reason = error instanceof Error ? error.message : String(error);
                showBubble(`翻译失败：${reason}`, text, { rect });
            });
        }, 180);
    });
    // ── 输入框翻译：连按 3 次空格 / Alt+I 直接替换；停顿实时浮窗 ──
    let spaceStreak = { count: 0, at: 0 };
    let inputFloatPanel = null;
    let inputFloatEl = null;
    let inputFloatTimer = 0;
    let inputFloatSeq = 0;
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
    function readEditable(el) {
        const raw = el.isContentEditable ? el.innerText : el.value;
        return String(raw || "");
    }
    function writeEditable(el, value) {
        if (el.isContentEditable) {
            el.innerText = value;
        }
        else {
            // 走原生 setter，页面框架（React/Vue）才认这次赋值
            const input = el;
            const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")?.set;
            if (setter)
                setter.call(input, value);
            else
                input.value = value;
        }
        el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    function closeInputFloat() {
        clearTimeout(inputFloatTimer);
        inputFloatTimer = 0;
        inputFloatSeq += 1;
        if (inputFloatPanel)
            inputFloatPanel.remove();
        inputFloatPanel = null;
        inputFloatEl = null;
    }
    function positionInputFloat(el) {
        if (!inputFloatPanel)
            return;
        const rect = el.getBoundingClientRect();
        const viewW = window.innerWidth || document.documentElement.clientWidth;
        const viewH = window.innerHeight || document.documentElement.clientHeight;
        const width = Math.min(Math.max(rect.width, 280), viewW - 16);
        inputFloatPanel.style.width = `${width}px`;
        const height = inputFloatPanel.offsetHeight || 120;
        let left = Math.max(8, Math.min(rect.left, viewW - width - 8));
        let top = rect.bottom + 6;
        if (top + height > viewH - 8)
            top = Math.max(8, rect.top - height - 6);
        inputFloatPanel.style.left = `${left}px`;
        inputFloatPanel.style.top = `${top}px`;
    }
    function showInputFloat(el, original, translated) {
        closeInputFloat();
        const node = document.createElement("div");
        node.className = "butler-input-float";
        node.setAttribute("role", "dialog");
        node.setAttribute("aria-label", "Butler 输入框译文");
        node.dataset.source = original.slice(0, 80);
        const target = document.createElement("div");
        target.className = "butler-input-float-target";
        target.textContent = translated;
        node.appendChild(target);
        const tools = document.createElement("div");
        tools.className = "butler-input-float-tools";
        const addButton = (label, className, onClick) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = className;
            btn.textContent = label;
            btn.addEventListener("mousedown", (event) => event.preventDefault());
            btn.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                onClick();
            });
            tools.appendChild(btn);
        };
        addButton("替换原文", "butler-input-float-replace", () => {
            writeEditable(el, translated);
            closeInputFloat();
        });
        addButton("保留双语", "butler-input-float-bilingual", () => {
            writeEditable(el, translated === original ? original : `${original}\n\n${translated}`);
            closeInputFloat();
        });
        addButton("复制", "butler-input-float-copy", () => {
            void copyText(translated);
        });
        addButton("关闭", "butler-input-float-close", closeInputFloat);
        node.appendChild(tools);
        node.addEventListener("mousedown", (event) => event.stopPropagation());
        document.documentElement.appendChild(node);
        inputFloatPanel = node;
        inputFloatEl = el;
        positionInputFloat(el);
    }
    function scheduleInputFloat(el) {
        clearTimeout(inputFloatTimer);
        if (!settings.inputFloat) {
            closeInputFloat();
            return;
        }
        const original = readEditable(el).trim();
        if (!original || original.length < Math.max(3, settings.minChars)) {
            if (inputFloatPanel)
                closeInputFloat();
            return;
        }
        if (ButlerShared.looksLikeTargetLang(original, settings.target)) {
            if (inputFloatPanel)
                closeInputFloat();
            return;
        }
        const myEl = el;
        inputFloatTimer = window.setTimeout(() => {
            inputFloatTimer = 0;
            if (!settings.inputFloat || !myEl.isConnected)
                return;
            if (inputFloatPanel && inputFloatEl === myEl && inputFloatPanel.dataset.source === original.slice(0, 80)) {
                return;
            }
            const mySeq = ++inputFloatSeq;
            if (inputFloatPanel && inputFloatEl === myEl) {
                const target = inputFloatPanel.querySelector(".butler-input-float-target");
                if (target)
                    target.textContent = "翻译中…";
            }
            rpc("translate.text", {
                text: original,
                to: settings.target,
                from: "auto",
            })
                .then((data) => {
                if (mySeq !== inputFloatSeq || !settings.inputFloat || !myEl.isConnected)
                    return;
                const translated = String(data?.translated || "").trim();
                if (!translated)
                    return;
                showInputFloat(myEl, original, translated);
            })
                .catch((error) => {
                if (mySeq !== inputFloatSeq)
                    return;
                const reason = error instanceof Error ? error.message : String(error);
                showInputFloat(myEl, original, `翻译失败：${reason}`);
            });
        }, 650);
    }
    async function translateInput(el) {
        const original = readEditable(el).trim();
        if (!original)
            return;
        closeInputFloat();
        try {
            const payload = { text: original, to: settings.target, from: "auto" };
            const data = await rpc("translate.text", payload);
            const translated = String(data?.translated || "").trim();
            if (!translated)
                return;
            const finalText = settings.inputMode === "bilingual" && translated !== original
                ? `${original}\n\n${translated}`
                : translated;
            writeEditable(el, finalText);
        }
        catch (error) {
            console.warn("[butler-translate] 输入框翻译失败：", error);
        }
    }
    document.addEventListener("input", (event) => {
        const target = event.target;
        if (!isEditable(target))
            return;
        if (!settings.inputFloat || isDisabledSite()) {
            closeInputFloat();
            return;
        }
        if (inputFloatEl && inputFloatEl !== target)
            closeInputFloat();
        scheduleInputFloat(target);
    }, true);
    document.addEventListener("focusin", (event) => {
        if (!inputFloatPanel)
            return;
        const target = event.target;
        if (target === inputFloatEl)
            return;
        if (target instanceof Node && inputFloatPanel.contains(target))
            return;
        closeInputFloat();
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === " " && !event.isComposing) {
            if (!isEditable(event.target)) {
                /* 非输入框不参与三击空格 */
            }
            else {
                const now = Date.now();
                spaceStreak =
                    now - spaceStreak.at < 700
                        ? { count: spaceStreak.count + 1, at: now }
                        : { count: 1, at: now };
                if (spaceStreak.count >= 3) {
                    spaceStreak = { count: 0, at: 0 };
                    event.preventDefault();
                    void translateInput(event.target);
                }
            }
            return;
        }
        if (event.key === "Space" && !event.isComposing) {
            /* 兼容部分浏览器 key 值差异：走同样逻辑 */
            if (!isEditable(event.target))
                return;
            const now = Date.now();
            spaceStreak =
                now - spaceStreak.at < 700
                    ? { count: spaceStreak.count + 1, at: now }
                    : { count: 1, at: now };
            if (spaceStreak.count >= 3) {
                spaceStreak = { count: 0, at: 0 };
                event.preventDefault();
                void translateInput(event.target);
            }
        }
    }, true);
    // ── 浮球：一键开关本页翻译 ──
    function syncFloatingBall() {
        if (!IS_TOP || !settings.floatingBall || isDisabledSite()) {
            if (ball) {
                ball.remove();
                ball = null;
            }
            return;
        }
        if (ball) {
            ball.classList.toggle("active", effectiveMode() !== "off");
            return;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "butler-float-ball";
        button.title = "Butler 翻译：点击开关双语对照（Alt+T）";
        button.textContent = "译";
        button.addEventListener("click", (event) => {
            event.stopPropagation();
            const mode = effectiveMode();
            if (mode === "off")
                void ButlerShared.saveSettings({ mode: "bilingual" });
            else
                void ButlerShared.saveSettings({ mode: "off" });
        });
        document.documentElement.appendChild(button);
        ball = button;
        ball.classList.toggle("active", effectiveMode() !== "off");
    }
    // ── 与弹窗 / 后台的对话 ──
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
        if (!message)
            return undefined;
        if (message.type === "butler-status") {
            const status = {
                running,
                mode: effectiveMode(),
                stats,
                supported: true,
                siteRule,
            };
            sendResponse(status);
            return true;
        }
        if (message.type === "butler-start") {
            if (ruleStartMode === "off" || siteRule?.action === "never") {
                sendResponse({ ok: false, error: "本站被网站规则设为永不翻译" });
                return true;
            }
            if (settings.mode === "off")
                void ButlerShared.saveSettings({ mode: "bilingual" });
            ruleStartMode = null;
            start();
            sendResponse({ ok: true });
            return true;
        }
        if (message.type === "butler-stop") {
            stop();
            sendResponse({ ok: true });
            return true;
        }
        if (message.type === "butler-translate-input") {
            const active = document.activeElement;
            if (isEditable(active))
                void translateInput(active);
            sendResponse({ ok: true });
            return true;
        }
        if (message.type === "butler-selection-result") {
            if (message.error)
                showBubble(`翻译失败：${message.error}`, message.source || "");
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
        refreshRule();
        applyMode();
        syncCustomCss();
        syncFloatingBall();
        const url = location.href;
        const isWeb = /^https?:|^file:/.test(url);
        if (!isWeb || isDisabledSite())
            return;
        const pageLang = (document.documentElement.lang || "").toLowerCase();
        const target = settings.target.toLowerCase();
        const sameLang = target.startsWith("zh") && (pageLang.startsWith("zh") || looksChinese());
        const wantAuto = ruleStartMode !== null || settings.auto;
        if (effectiveMode() !== "off" && wantAuto && !sameLang)
            start();
    });
})();
