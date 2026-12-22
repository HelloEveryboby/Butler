import assert from 'node:assert/strict';
import test from 'node:test';

import {
  createConversation,
  isActiveJob,
  titleFrom,
  toModelMessages,
  trimMessages,
  upsertConversation,
} from '../src/lib/conversation.ts';
import type { ChatJob, ChatMessage, Conversation } from '../src/lib/types.ts';

test('新会话保留独立模式与远程会话标识', () => {
  const conversation = createConversation('standalone');
  assert.equal(conversation.mode, 'standalone');
  assert.match(conversation.sessionId, /^mobile-conv-/);
  assert.deepEqual(conversation.messages, []);
});

test('标题压缩空白并限制长度', () => {
  assert.equal(titleFrom('  整理\n  今天的    待办  '), '整理 今天的 待办');
  assert.equal(titleFrom('一'.repeat(30)).length, 25);
  assert.equal(titleFrom(''), '新对话');
});

test('upsert 将会话移到最前并限制总量', () => {
  const items = Array.from({ length: 35 }, (_, index) => ({
    ...createConversation('remote'),
    id: `c${index}`,
  }));
  const updated = { ...items[20], title: '更新' } as Conversation;
  const result = upsertConversation(items, updated);
  assert.equal(result.length, 30);
  assert.equal(result[0].id, updated.id);
  assert.equal(new Set(result.map((item) => item.id)).size, 30);
});

test('模型上下文排除空回复和失败回复且只保留最近 20 条', () => {
  const messages: ChatMessage[] = Array.from({ length: 24 }, (_, index) => ({
    id: `${index}`,
    role: index % 2 ? 'assistant' : 'user',
    content: `消息 ${index}`,
    createdAt: index,
    status: index === 22 ? 'failed' : 'done',
  }));
  messages.push({ ...messages[1], id: 'blank', content: '  ', status: 'done' });
  const result = toModelMessages(messages);
  assert.equal(result.length, 20);
  assert.ok(result.every((message) => message.content.trim()));
  assert.ok(result.every((message) => message.content !== '消息 22'));
});

test('消息数量限制保留最新消息', () => {
  const messages: ChatMessage[] = Array.from({ length: 105 }, (_, index) => ({
    id: `${index}`,
    role: 'user',
    content: `${index}`,
    createdAt: index,
    status: 'done',
  }));
  const result = trimMessages(messages);
  assert.equal(result.length, 100);
  assert.equal(result[0].content, '5');
  assert.equal(result[99].content, '104');
});

test('只有执行中和待确认作业需要轮询', () => {
  const base = { job_id: 'j', session_id: 's', result: '', error: '', step_count: 0 };
  assert.equal(isActiveJob({ ...base, status: 'running' } as ChatJob), true);
  assert.equal(isActiveJob({ ...base, status: 'waiting_confirm' } as ChatJob), true);
  assert.equal(isActiveJob({ ...base, status: 'done' } as ChatJob), false);
});
