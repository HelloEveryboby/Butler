import assert from 'node:assert/strict';
import test from 'node:test';

import {
  normalizeBaseUrl,
  sendStandaloneMessage,
  startRemoteChat,
  testRemoteConnection,
} from '../src/lib/api.ts';
import { DEFAULT_SETTINGS, type AppSettings, type ChatMessage } from '../src/lib/types.ts';

const remote: AppSettings = {
  ...DEFAULT_SETTINGS,
  remoteBaseUrl: 'https://butler.local:5001/',
  remoteToken: 'secret-token',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

test('地址规范化移结尾斜线并拒绝非 HTTP 协议', () => {
  assert.equal(normalizeBaseUrl(' https://example.com/v1/ '), 'https://example.com/v1');
  assert.throws(() => normalizeBaseUrl('ftp://example.com'), /只支持 HTTP 或 HTTPS/);
  assert.throws(() => normalizeBaseUrl(''), /请先填写/);
});

test('远程对话使用既有泛化接口、Bearer 令牌和会话 ID', async () => {
  let requestUrl = '';
  let requestInit: RequestInit | undefined;
  const fetchMock: typeof fetch = async (input, init) => {
    requestUrl = String(input);
    requestInit = init;
    return jsonResponse({ success: true, job: { job_id: 'job-1', status: 'running' } });
  };
  const result = await startRemoteChat(remote, '整理文件', 'session-1', fetchMock);
  assert.equal(result.job.job_id, 'job-1');
  assert.equal(requestUrl, 'https://butler.local:5001/api/features/ui/chat/start');
  assert.equal(requestInit?.method, 'POST');
  assert.deepEqual(JSON.parse(String(requestInit?.body)), {
    text: '整理文件',
    session_id: 'session-1',
  });
  assert.equal((requestInit?.headers as Record<string, string>).Authorization, 'Bearer secret-token');
});

test('连接测试先检查健康再读取受保护配置', async () => {
  const paths: string[] = [];
  const fetchMock: typeof fetch = async (input) => {
    const url = String(input);
    paths.push(url);
    if (url.endsWith('/healthz')) return jsonResponse({ status: 'ok' });
    return jsonResponse({
      success: true,
      version: '2.0.0',
      llm: { configured: true, model: 'deepseek-chat' },
    });
  };
  const result = await testRemoteConnection(remote, fetchMock);
  assert.equal(result.version, '2.0.0');
  assert.deepEqual(paths, [
    'https://butler.local:5001/healthz',
    'https://butler.local:5001/api/features/ui/bootstrap',
  ]);
});

test('401 返回可操作的中文错误且不泄露令牌', async () => {
  const fetchMock: typeof fetch = async () => jsonResponse({ detail: 'unauthorized' }, 401);
  await assert.rejects(
    async () => startRemoteChat(remote, '你好', 's', fetchMock),
    (error: Error) => {
      assert.match(error.message, /访问令牌/);
      assert.doesNotMatch(error.message, /secret-token/);
      return true;
    },
  );
});

test('独立模式发送最近对话并解析文本内容', async () => {
  let payload: {
    model: string;
    stream: boolean;
    messages: { role: string; content: string }[];
  };
  let requestUrl = '';
  const fetchMock: typeof fetch = async (input, init) => {
    requestUrl = String(input);
    payload = JSON.parse(String(init?.body));
    return jsonResponse({ choices: [{ message: { content: '  已收到。  ' } }] });
  };
  const messages: ChatMessage[] = [
    { id: 'u', role: 'user', content: '你好', createdAt: 1, status: 'done' },
  ];
  const result = await sendStandaloneMessage(
    { ...DEFAULT_SETTINGS, standaloneApiKey: 'model-key' },
    messages,
    undefined,
    fetchMock,
  );
  assert.equal(result, '已收到。');
  assert.equal(requestUrl, 'https://api.deepseek.com/chat/completions');
  assert.equal(payload.model, 'deepseek-chat');
  assert.equal(payload.stream, false);
  assert.equal(payload.messages[0].role, 'system');
  assert.match(payload.messages[0].content, /没有电脑文件/);
  assert.deepEqual(payload.messages[1], { role: 'user', content: '你好' });
});

test('独立模式支持完整 chat completions 地址与内容块', async () => {
  let requestUrl = '';
  const fetchMock: typeof fetch = async (input) => {
    requestUrl = String(input);
    return jsonResponse({
      choices: [{ message: { content: [{ type: 'text', text: '第一' }, { text: '部分' }] } }],
    });
  };
  const result = await sendStandaloneMessage(
    {
      ...DEFAULT_SETTINGS,
      standaloneBaseUrl: 'https://example.com/v1/chat/completions/',
      standaloneApiKey: 'key',
    },
    [{ id: 'u', role: 'user', content: '继续', createdAt: 1, status: 'done' }],
    undefined,
    fetchMock,
  );
  assert.equal(requestUrl, 'https://example.com/v1/chat/completions');
  assert.equal(result, '第一部分');
});
