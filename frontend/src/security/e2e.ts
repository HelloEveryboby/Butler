/**
 * Butler API 应用层端到端加密（WebCrypto）。
 *
 * 与 butler/core/e2e_crypto.py 完全兼容：
 *   HKDF-SHA256(token, salt, "butler-e2e|v1|<context>") -> AES-256-GCM
 *   AAD = "butler-e2e|v1|<context>|<ts>|<kid>"
 */

export interface E2EEnvelope {
  v: 1;
  alg: 'AES-256-GCM';
  kid: string;
  ts: number;
  salt: string;
  nonce: string;
  ct: string;
}

const VERSION = 1;
const ALG = 'AES-256-GCM' as const;
const FUTURE_SKEW_SECONDS = 60;

function bytesToB64(bytes: Uint8Array): string {
  let binary = '';
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}

function b64ToBytes(value: string): Uint8Array {
  const binary = atob(value);
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

function hex(bytes: ArrayBuffer): string {
  return Array.from(new Uint8Array(bytes))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

async function fingerprint(token: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(token));
  return hex(digest).slice(0, 16);
}

async function deriveKey(token: string, context: string, salt: Uint8Array): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey(
    'raw', new TextEncoder().encode(token), { name: 'HKDF' }, false, ['deriveKey']
  );
  return crypto.subtle.deriveKey(
    {
      name: 'HKDF',
      hash: 'SHA-256',
      salt,
      info: new TextEncoder().encode(`butler-e2e|v1|${context}`),
    },
    base,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt']
  );
}

function aad(context: string, ts: number, kid: string): Uint8Array {
  return new TextEncoder().encode(`butler-e2e|v1|${context}|${ts}|${kid}`);
}

export function isE2EEnvelope(data: unknown): data is E2EEnvelope {
  if (!data || typeof data !== 'object') return false;
  const e = data as Partial<E2EEnvelope>;
  return e.v === VERSION && e.alg === ALG && !!e.ts && !!e.nonce && !!e.ct;
}

export async function encryptApiPayload(
  payload: unknown,
  token: string,
  context = 'rest'
): Promise<E2EEnvelope> {
  const saltArr = crypto.getRandomValues(new Uint8Array(16));
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const ts = Math.floor(Date.now() / 1000);
  const kid = await fingerprint(token);
  const key = await deriveKey(token, context, saltArr);
  const plaintext = new TextEncoder().encode(JSON.stringify(payload));
  const ciphertext = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv: nonce, additionalData: aad(context, ts, kid) },
    key,
    plaintext
  );
  return {
    v: VERSION,
    alg: ALG,
    kid,
    ts,
    salt: bytesToB64(saltArr),
    nonce: bytesToB64(nonce),
    ct: bytesToB64(new Uint8Array(ciphertext)),
  };
}

export async function decryptApiPayload<T = unknown>(
  envelope: E2EEnvelope,
  token: string,
  context = 'rest',
  ttlSeconds = 300
): Promise<T> {
  if (!isE2EEnvelope(envelope)) throw new Error('不是有效的 E2E 信封');
  const kid = await fingerprint(token);
  if (envelope.kid !== kid) throw new Error('E2E 密钥不匹配');
  const now = Math.floor(Date.now() / 1000);
  if (envelope.ts - now > FUTURE_SKEW_SECONDS) throw new Error('E2E 时间戳来自未来');
  if (now - envelope.ts > ttlSeconds) throw new Error('E2E 信封已过期');

  const key = await deriveKey(token, context, b64ToBytes(envelope.salt));
  const plaintext = await crypto.subtle.decrypt(
    {
      name: 'AES-GCM',
      iv: b64ToBytes(envelope.nonce),
      additionalData: aad(context, envelope.ts, kid),
    },
    key,
    b64ToBytes(envelope.ct)
  );
  return JSON.parse(new TextDecoder().decode(plaintext)) as T;
}

/** 读取本地 E2E 配置；未配置时返回 null，调用方回退明文端点。 */
export function localE2EConfig(): { token: string; ttl: number } | null {
  try {
    const token = localStorage.getItem('butler_api_token') || '';
    const enabled = localStorage.getItem('butler_e2e') === '1';
    const ttl = parseInt(localStorage.getItem('butler_e2e_ttl') || '300', 10) || 300;
    return enabled && token ? { token, ttl } : null;
  } catch {
    return null;
  }
}
