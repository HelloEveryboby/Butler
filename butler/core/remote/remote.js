const encoder = new TextEncoder();
const decoder = new TextDecoder();
const tokenInput = document.querySelector("#token");
const e2eSecretInput = document.querySelector("#e2e-secret");
const messageInput = document.querySelector("#message");
const sendButton = document.querySelector("#send");
const statusNode = document.querySelector("#status");
const connectionNode = document.querySelector("#connection");
const conversation = document.querySelector("#conversation");

tokenInput.value = sessionStorage.getItem("butler-api-token") || "";
e2eSecretInput.value = sessionStorage.getItem("butler-e2e-secret") || "";
const sessionKey = "butler-remote-session";
let sessionId = sessionStorage.getItem(sessionKey);
let hasSession = Boolean(sessionId);
if (!sessionId) {
  if (typeof crypto.randomUUID === "function") {
    sessionId = `pwa-${crypto.randomUUID()}`;
  } else {
    const random = crypto.getRandomValues(new Uint8Array(16));
    sessionId = `pwa-${[...random].map(byte => byte.toString(16).padStart(2, "0")).join("")}`;
  }
  sessionStorage.setItem(sessionKey, sessionId);
}

function bytesToBase64(bytes) {
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 8192) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  }
  return btoa(binary);
}

function base64ToBytes(value) {
  const binary = atob(value);
  return Uint8Array.from(binary, char => char.charCodeAt(0));
}

async function keyId(secret) {
  if (!window.isSecureContext || !crypto.subtle) {
    throw new Error("当前浏览器不支持 WebCrypto；请使用现代浏览器并通过 HTTPS 或 localhost 访问");
  }
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(secret));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, "0")).join("").slice(0, 16);
}

async function deriveKey(secret, salt) {
  const material = await crypto.subtle.importKey("raw", encoder.encode(secret), "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    { name: "HKDF", hash: "SHA-256", salt, info: encoder.encode("butler-e2e|v1|rest") },
    material,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"]
  );
}

function aad(timestamp, kid) {
  return encoder.encode(`butler-e2e|v1|rest|${timestamp}|${kid}`);
}

async function encryptPayload(payload, secret) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const timestamp = Math.floor(Date.now() / 1000);
  const kid = await keyId(secret);
  const key = await deriveKey(secret, salt);
  const plaintext = encoder.encode(JSON.stringify(payload));
  const ciphertext = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv: nonce, additionalData: aad(timestamp, kid), tagLength: 128 },
    key,
    plaintext
  );
  return {
    v: 1,
    alg: "AES-256-GCM",
    kid,
    ts: timestamp,
    salt: bytesToBase64(salt),
    nonce: bytesToBase64(nonce),
    ct: bytesToBase64(new Uint8Array(ciphertext)),
    ttl: 300
  };
}

async function decryptPayload(envelope, secret) {
  if (!envelope || envelope.v !== 1 || envelope.alg !== "AES-256-GCM") {
    throw new Error("服务端未返回有效的 E2E 信封");
  }
  const now = Math.floor(Date.now() / 1000);
  if (envelope.ts - now > 60 || now - envelope.ts > (envelope.ttl || 300)) {
    throw new Error("E2E 响应已过期或时间戳无效");
  }
  const kid = await keyId(secret);
  if (envelope.kid !== kid) {
    throw new Error("E2E 密钥不匹配");
  }
  const key = await deriveKey(secret, base64ToBytes(envelope.salt));
  const plaintext = await crypto.subtle.decrypt(
    {
      name: "AES-GCM",
      iv: base64ToBytes(envelope.nonce),
      additionalData: aad(envelope.ts, kid),
      tagLength: 128
    },
    key,
    base64ToBytes(envelope.ct)
  );
  return JSON.parse(decoder.decode(plaintext));
}

function token() {
  const value = tokenInput.value.trim();
  if (!value) {
    tokenInput.focus();
    throw new Error("请先填写 API Token");
  }
  sessionStorage.setItem("butler-api-token", value);
  return value;
}

function e2eSecret() {
  const value = e2eSecretInput.value.trim();
  sessionStorage.setItem("butler-e2e-secret", value);
  return value || token();
}

async function apiFetch(path, options = {}) {
  const secret = token();
  const headers = { ...options.headers, Authorization: `Bearer ${secret}` };
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (_) {
      // 非 JSON 错误只展示状态码，避免把代理页面注入对话。
    }
    throw new Error(detail);
  }
  return response.json();
}

function appendMessage(text, role, isError = false) {
  conversation.querySelector(".empty")?.remove();
  const node = document.createElement("div");
  node.className = `message ${role}${isError ? " error" : ""}`;
  node.textContent = text;
  conversation.append(node);
  node.scrollIntoView({ behavior: "smooth", block: "end" });
}

async function verifyConnection() {
  const body = await apiFetch("/api/e2e/info");
  if (!body.enabled || body.alg !== "AES-256-GCM") {
    throw new Error("服务端未启用兼容的 E2E 加密");
  }
  connectionNode.textContent = "已连接 · E2E";
  connectionNode.classList.add("connected");
  statusNode.textContent = `密钥指纹 ${body.key_id}`;
}

document.querySelector("#connect").addEventListener("click", async () => {
  const button = document.querySelector("#connect");
  button.disabled = true;
  try {
    await verifyConnection();
  } catch (error) {
    connectionNode.textContent = "连接失败";
    connectionNode.classList.remove("connected");
    statusNode.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  const message = messageInput.value.trim();
  if (!message) return;

  sendButton.disabled = true;
  try {
    token();
    const encryptionSecret = e2eSecret();
    const envelope = await encryptPayload(
      { message, session_id: sessionId, resume: hasSession },
      encryptionSecret
    );
    appendMessage(message, "user");
    messageInput.value = "";
    statusNode.textContent = "本地 Butler 正在处理…";
    const encryptedResult = await apiFetch("/api/e2e/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(envelope)
    });
    const result = await decryptPayload(encryptedResult, encryptionSecret);
    const responseText = result.response || result.report || result.error || "任务已完成，但没有文本回复。";
    appendMessage(responseText, "assistant", result.status === "failed" || result.status === "invalid");
    statusNode.textContent = `状态: ${result.status || "unknown"}`;
    if (result.status !== "invalid") {
      hasSession = true;
      connectionNode.textContent = "已连接 · E2E";
      connectionNode.classList.add("connected");
    }
  } catch (error) {
    appendMessage(error.message, "assistant", true);
    statusNode.textContent = "发送失败，请检查连接和 Token";
  } finally {
    sendButton.disabled = false;
    messageInput.focus();
  }
});

messageInput.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    document.querySelector("#chat-form").requestSubmit();
  }
});

if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/remote-sw.js", { scope: "/remote" }).catch(() => {
      // PWA 离线缓存不可用时，在线加密对话仍可工作。
    });
  });
}
