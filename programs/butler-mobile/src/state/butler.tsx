import {
  createContext,
  type PropsWithChildren,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

import {
  ApiError,
  pollRemoteChat,
  respondRemoteApproval,
  sendStandaloneMessage,
  startRemoteChat,
  stopRemoteChat,
} from '@/lib/api';
import {
  createConversation,
  createMessage,
  isActiveJob,
  titleFrom,
  trimMessages,
  upsertConversation,
} from '@/lib/conversation';
import {
  loadConversations,
  loadSettings,
  saveConversations,
  saveSettings as persistSettings,
} from '@/lib/storage';
import {
  DEFAULT_SETTINGS,
  type AppMode,
  type AppSettings,
  type ChatJob,
  type ChatMessage,
  type Conversation,
} from '@/lib/types';

interface ActiveJob {
  conversationId: string;
  messageId: string;
  job: ChatJob;
}

interface ButlerContextValue {
  ready: boolean;
  settings: AppSettings;
  conversations: Conversation[];
  currentConversation: Conversation;
  busyConversationId: string | null;
  storageError: string;
  saveSettings: (settings: AppSettings) => Promise<void>;
  sendMessage: (text: string) => Promise<void>;
  stopCurrent: () => Promise<void>;
  respondApproval: (id: string, approved: boolean) => Promise<void>;
  newConversation: (mode?: AppMode) => void;
  selectConversation: (id: string) => void;
  deleteConversation: (id: string) => void;
  clearHistory: () => void;
  changeMode: (mode: AppMode) => Promise<void>;
}

const ButlerContext = createContext<ButlerContextValue | null>(null);

export function ButlerProvider({ children }: PropsWithChildren) {
  const [ready, setReady] = useState(false);
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [currentId, setCurrentId] = useState('');
  const [activeJob, setActiveJob] = useState<ActiveJob | null>(null);
  const [busyConversationId, setBusyConversationId] = useState<string | null>(null);
  const [storageError, setStorageError] = useState('');
  const busyRef = useRef<string | null>(null);
  const standaloneController = useRef<AbortController | null>(null);

  const currentConversation =
    conversations.find((conversation) => conversation.id === currentId) ??
    conversations[0] ??
    createConversation(settings.mode);

  useEffect(() => {
    let mounted = true;
    void Promise.all([loadSettings(), loadConversations()])
      .then(([loadedSettings, history]) => {
        if (!mounted) return;
        const initial = history.length ? history : [createConversation(loadedSettings.mode)];
        setSettings(loadedSettings);
        setConversations(initial);
        setCurrentId(initial[0]?.id ?? '');
        const pendingConversation = initial.find((conversation) =>
          conversation.messages.some((message) => isActiveJob(message.job)),
        );
        const pendingMessage = pendingConversation?.messages.find((message) =>
          isActiveJob(message.job),
        );
        if (pendingConversation && pendingMessage?.job) {
          busyRef.current = pendingConversation.id;
          setBusyConversationId(pendingConversation.id);
          setActiveJob({
            conversationId: pendingConversation.id,
            messageId: pendingMessage.id,
            job: pendingMessage.job,
          });
        }
        setReady(true);
      })
      .catch((error) => {
        if (!mounted) return;
        const conversation = createConversation(DEFAULT_SETTINGS.mode);
        setConversations([conversation]);
        setCurrentId(conversation.id);
        setStorageError(`本机存储读取失败：${(error as Error).message}`);
        setReady(true);
      });
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!ready) return;
    void saveConversations(conversations)
      .then(() => setStorageError(''))
      .catch(() => setStorageError('对话暂时无法写入本机存储，请不要清理应用数据。'));
  }, [conversations, ready]);

  const clearBusy = useCallback((conversationId: string) => {
    if (busyRef.current === conversationId) {
      busyRef.current = null;
      setBusyConversationId(null);
    }
  }, []);

  const patchMessage = useCallback(
    (conversationId: string, messageId: string, patch: Partial<ChatMessage>) => {
      setConversations((items) => {
        const conversation = items.find((item) => item.id === conversationId);
        if (!conversation) return items;
        const updated: Conversation = {
          ...conversation,
          updatedAt: Date.now(),
          messages: trimMessages(
            conversation.messages.map((message) =>
              message.id === messageId ? { ...message, ...patch } : message,
            ),
          ),
        };
        return upsertConversation(items, updated);
      });
    },
    [],
  );

  useEffect(() => {
    if (!activeJob) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;

    const poll = async () => {
      try {
        const { job } = await pollRemoteChat(settings, activeJob.job.job_id);
        if (disposed) return;
        patchMessage(activeJob.conversationId, activeJob.messageId, {
          job,
          content: job.result || '',
          error: job.error || undefined,
          status: job.status === 'failed' ? 'failed' : job.status === 'stopped' ? 'stopped' : isActiveJob(job) ? 'sending' : 'done',
        });
        if (isActiveJob(job)) {
          timer = setTimeout(poll, job.status === 'waiting_confirm' ? 1500 : 1000);
        } else {
          setActiveJob(null);
          clearBusy(activeJob.conversationId);
        }
      } catch (error) {
        if (disposed) return;
        if (error instanceof ApiError && error.code === 'not_found') {
          patchMessage(activeJob.conversationId, activeJob.messageId, {
            status: 'failed',
            error: '远程作业已失效，可能是 Butler 服务重启了。请重新发送。',
          });
          setActiveJob(null);
          clearBusy(activeJob.conversationId);
          return;
        }
        patchMessage(activeJob.conversationId, activeJob.messageId, {
          error: `进度更新失败：${(error as Error).message} 正在重试。`,
        });
        timer = setTimeout(poll, 3000);
      }
    };

    timer = setTimeout(poll, 500);
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [activeJob, clearBusy, patchMessage, settings]);

  const saveSettings = useCallback(async (next: AppSettings) => {
    await persistSettings(next);
    setSettings(next);
  }, []);

  const sendMessage = useCallback(
    async (rawText: string) => {
      const text = rawText.trim();
      const conversation = currentConversation;
      if (!text || !conversation || busyRef.current) return;

      busyRef.current = conversation.id;
      setBusyConversationId(conversation.id);
      setStorageError('');
      const user = createMessage('user', text);
      const assistant = createMessage('assistant', '');
      const baseMessages = [...conversation.messages, user];
      const updated: Conversation = {
        ...conversation,
        title: conversation.messages.length ? conversation.title : titleFrom(text),
        updatedAt: Date.now(),
        messages: trimMessages([...baseMessages, assistant]),
      };
      setConversations((items) => upsertConversation(items, updated));

      if (conversation.mode === 'standalone') {
        const controller = new AbortController();
        standaloneController.current = controller;
        try {
          const content = await sendStandaloneMessage(settings, baseMessages, controller.signal);
          patchMessage(conversation.id, assistant.id, { content, status: 'done', error: undefined });
        } catch (error) {
          const aborted = controller.signal.aborted;
          patchMessage(conversation.id, assistant.id, {
            status: aborted ? 'stopped' : 'failed',
            content: aborted ? '已停止。' : '',
            error: aborted ? undefined : (error as Error).message,
          });
        } finally {
          standaloneController.current = null;
          clearBusy(conversation.id);
        }
        return;
      }

      try {
        const { job } = await startRemoteChat(settings, text, conversation.sessionId);
        patchMessage(conversation.id, assistant.id, {
          job,
          status: isActiveJob(job) ? 'sending' : job.status === 'failed' ? 'failed' : 'done',
          content: job.result || '',
          error: job.error || undefined,
        });
        if (isActiveJob(job)) {
          setActiveJob({ conversationId: conversation.id, messageId: assistant.id, job });
        } else {
          clearBusy(conversation.id);
        }
      } catch (error) {
        patchMessage(conversation.id, assistant.id, {
          status: 'failed',
          error: (error as Error).message,
        });
        clearBusy(conversation.id);
      }
    },
    [clearBusy, currentConversation, patchMessage, settings],
  );

  const stopCurrent = useCallback(async () => {
    if (!currentConversation || busyRef.current !== currentConversation.id) return;
    if (currentConversation.mode === 'standalone') {
      standaloneController.current?.abort();
      return;
    }
    if (!activeJob) return;
    try {
      const { job } = await stopRemoteChat(settings, activeJob.job.job_id);
      patchMessage(activeJob.conversationId, activeJob.messageId, {
        job,
        status: 'stopped',
        content: job.result || '已请求停止。',
        error: undefined,
      });
      setActiveJob(null);
      clearBusy(activeJob.conversationId);
    } catch (error) {
      patchMessage(activeJob.conversationId, activeJob.messageId, {
        error: `停止失败：${(error as Error).message}`,
      });
    }
  }, [activeJob, clearBusy, currentConversation, patchMessage, settings]);

  const respondApproval = useCallback(
    async (id: string, approved: boolean) => {
      await respondRemoteApproval(settings, id, approved);
    },
    [settings],
  );

  const newConversation = useCallback(
    (mode?: AppMode) => {
      if (busyRef.current) return;
      const conversation = createConversation(mode ?? settings.mode);
      setConversations((items) => upsertConversation(items, conversation));
      setCurrentId(conversation.id);
    },
    [settings.mode],
  );

  const selectConversation = useCallback((id: string) => {
    setCurrentId(id);
  }, []);

  const deleteConversation = useCallback(
    (id: string) => {
      if (busyRef.current === id) return;
      let next = conversations.filter((conversation) => conversation.id !== id);
      if (!next.length) next = [createConversation(settings.mode)];
      setConversations(next);
      if (currentId === id) setCurrentId(next[0]?.id ?? '');
    },
    [conversations, currentId, settings.mode],
  );

  const clearHistory = useCallback(() => {
    if (busyRef.current) return;
    const conversation = createConversation(settings.mode);
    setConversations([conversation]);
    setCurrentId(conversation.id);
  }, [settings.mode]);

  const changeMode = useCallback(
    async (mode: AppMode) => {
      if (busyRef.current) return;
      const next = { ...settings, mode };
      await persistSettings(next);
      setSettings(next);
      const conversation = createConversation(mode);
      setConversations((items) => upsertConversation(items, conversation));
      setCurrentId(conversation.id);
    },
    [settings],
  );

  const value = useMemo<ButlerContextValue>(
    () => ({
      ready,
      settings,
      conversations,
      currentConversation,
      busyConversationId,
      storageError,
      saveSettings,
      sendMessage,
      stopCurrent,
      respondApproval,
      newConversation,
      selectConversation,
      deleteConversation,
      clearHistory,
      changeMode,
    }),
    [
      ready,
      settings,
      conversations,
      currentConversation,
      busyConversationId,
      storageError,
      saveSettings,
      sendMessage,
      stopCurrent,
      respondApproval,
      newConversation,
      selectConversation,
      deleteConversation,
      clearHistory,
      changeMode,
    ],
  );

  return <ButlerContext.Provider value={value}>{children}</ButlerContext.Provider>;
}

export function useButler(): ButlerContextValue {
  const context = useContext(ButlerContext);
  if (!context) throw new Error('useButler 必须在 ButlerProvider 内使用');
  return context;
}
