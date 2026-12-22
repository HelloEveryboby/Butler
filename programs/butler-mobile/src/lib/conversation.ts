import type { AppMode, ChatJob, ChatMessage, Conversation } from './types';

export const MAX_CONVERSATIONS = 30;
export const MAX_MESSAGES = 100;

export function makeId(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`;
}

export function createConversation(mode: AppMode): Conversation {
  const id = makeId('conv');
  const now = Date.now();
  return {
    id,
    sessionId: `mobile-${id}`,
    mode,
    title: '新对话',
    createdAt: now,
    updatedAt: now,
    messages: [],
  };
}

export function createMessage(role: 'user' | 'assistant', content: string): ChatMessage {
  return {
    id: makeId('msg'),
    role,
    content,
    createdAt: Date.now(),
    status: role === 'user' ? 'done' : 'sending',
  };
}

export function titleFrom(text: string): string {
  const compact = text.trim().replace(/\s+/g, ' ');
  return compact.length > 24 ? `${compact.slice(0, 24)}…` : compact || '新对话';
}

export function upsertConversation(
  conversations: Conversation[],
  conversation: Conversation,
): Conversation[] {
  const next = [conversation, ...conversations.filter((item) => item.id !== conversation.id)];
  return next.slice(0, MAX_CONVERSATIONS);
}

export function trimMessages(messages: ChatMessage[]): ChatMessage[] {
  return messages.slice(-MAX_MESSAGES);
}

export function toModelMessages(
  messages: ChatMessage[],
): { role: 'user' | 'assistant'; content: string }[] {
  return messages
    .filter(
      (message) =>
        (message.role === 'user' || message.role === 'assistant') &&
        message.status !== 'failed' &&
        message.status !== 'stopped' &&
        message.content.trim().length > 0,
    )
    .slice(-20)
    .map((message) => ({ role: message.role, content: message.content.trim() }));
}

export function isActiveJob(job?: ChatJob): boolean {
  return job?.status === 'running' || job?.status === 'waiting_confirm';
}
