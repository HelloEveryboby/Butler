import { useCallback, useEffect, useRef, useState } from 'react';
import {
  pollChat,
  respondApproval,
  startChat,
  stopChat,
  type ApprovalAction,
  type ChatJob,
  type ChatStep,
} from '../../services/coreClient';

export type ChatStatus = 'running' | 'waiting' | 'done' | 'failed' | 'stopped';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  at: number;
  status: ChatStatus;
  steps: ChatStep[];
  pending: ApprovalAction[];
  jobId?: string;
  error?: string;
}

interface ActiveJob {
  jobId: string;
  messageId: string;
}

const POLL_INTERVAL = 900;
const WAITING_INTERVAL = 1300;
const MAX_FAILURES = 3;

function mapStatus(status?: string): ChatStatus {
  switch (status) {
    case 'running':
      return 'running';
    case 'waiting_confirm':
      return 'waiting';
    case 'stopped':
      return 'stopped';
    case 'failed':
      return 'failed';
    default:
      return 'done';
  }
}

function describeError(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return '请求没有完成，请稍后重试。';
}

function newId(prefix: string): string {
  return `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

export function useChatSession() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [activeJob, setActiveJob] = useState<ActiveJob | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [approvalBusyId, setApprovalBusyId] = useState<string | null>(null);
  const sessionId = useRef(`mobile-${Date.now().toString(36)}`).current;
  const busyRef = useRef(false);

  const patch = useCallback((id: string, next: Partial<ChatMessage>) => {
    setMessages((previous) =>
      previous.map((message) => (message.id === id ? { ...message, ...next } : message)),
    );
  }, []);

  useEffect(() => {
    if (!activeJob) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    const tick = async () => {
      try {
        const { job, pending } = await pollChat(activeJob.jobId);
        if (cancelled) return;
        failures = 0;
        const running = job.status === 'running' || job.status === 'waiting_confirm';
        patch(activeJob.messageId, {
          status: mapStatus(job.status),
          text: job.result ?? '',
          steps: job.steps ?? [],
          pending,
          error: job.error ?? undefined,
        });
        if (running) {
          busyRef.current = true;
          timer = setTimeout(
            tick,
            job.status === 'waiting_confirm' ? WAITING_INTERVAL : POLL_INTERVAL,
          );
        } else {
          busyRef.current = false;
          setActiveJob(null);
        }
      } catch (pollError) {
        if (cancelled) return;
        failures += 1;
        if (failures >= MAX_FAILURES) {
          busyRef.current = false;
          patch(activeJob.messageId, {
            status: 'failed',
            error: `进度中断：${describeError(pollError)}`,
          });
          setActiveJob(null);
          return;
        }
        timer = setTimeout(tick, 1500);
      }
    };

    timer = setTimeout(tick, 400);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [activeJob, patch]);

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text || busyRef.current) return;
      setError(null);
      const assistantId = newId('a');
      setMessages((previous) => [
        ...previous,
        {
          id: newId('u'),
          role: 'user',
          text,
          at: Date.now(),
          status: 'done',
          steps: [],
          pending: [],
        },
        {
          id: assistantId,
          role: 'assistant',
          text: '',
          at: Date.now(),
          status: 'running',
          steps: [],
          pending: [],
        },
      ]);
      busyRef.current = true;
      setSending(true);
      try {
        const job: ChatJob = await startChat(text, sessionId);
        patch(assistantId, {
          jobId: job.job_id,
          status: mapStatus(job.status),
          text: job.result ?? '',
          steps: job.steps ?? [],
          error: job.error ?? undefined,
        });
        if (job.status === 'running' || job.status === 'waiting_confirm') {
          setActiveJob({ jobId: job.job_id, messageId: assistantId });
        } else {
          busyRef.current = false;
        }
      } catch (startError) {
        busyRef.current = false;
        patch(assistantId, { status: 'failed', error: describeError(startError) });
      } finally {
        setSending(false);
      }
    },
    [patch, sessionId],
  );

  const stop = useCallback(async () => {
    if (!activeJob) return;
    try {
      const job = await stopChat(activeJob.jobId);
      busyRef.current = false;
      patch(activeJob.messageId, {
        status: job ? mapStatus(job.status) : 'stopped',
        text: job?.result ?? '',
        steps: job?.steps ?? [],
        pending: [],
      });
      setActiveJob(null);
    } catch (stopError) {
      setError(`停止失败：${describeError(stopError)}`);
    }
  }, [activeJob, patch]);

  const approve = useCallback(async (actionId: string, approved: boolean) => {
    setApprovalBusyId(actionId);
    setError(null);
    try {
      await respondApproval(actionId, approved);
      setMessages((previous) =>
        previous.map((message) => ({
          ...message,
          pending: message.pending.filter((item) => item.id !== actionId),
        })),
      );
    } catch (approveError) {
      setError(`确认没有送达：${describeError(approveError)}`);
    } finally {
      setApprovalBusyId(null);
    }
  }, []);

  const reset = useCallback(() => {
    if (busyRef.current) return;
    setMessages([]);
    setError(null);
  }, []);

  return {
    messages,
    busy: sending || activeJob !== null,
    sending,
    error,
    approvalBusyId,
    send,
    stop,
    approve,
    reset,
  };
}
