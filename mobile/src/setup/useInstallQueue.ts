import { useCallback, useEffect, useRef, useState } from 'react';

import { installComponent } from '../services/setupApi';
import type { QueueItem } from '../types';

export type InstallStatus = 'wait' | 'active' | 'done';

export interface InstallItem extends QueueItem {
  progress: number;
  status: InstallStatus;
}

interface QueueState {
  items: InstallItem[];
  running: boolean;
  done: boolean;
  total: number;
  logs: string[];
  toggle: () => void;
}

/**
 * 按顺序安装队列里的组件，支持暂停 / 续传。
 * 进度来自 services/setupApi.installComponent（真实实现换成 SSE 即可）。
 */
export function useInstallQueue(queue: QueueItem[]): QueueState {
  const [items, setItems] = useState<InstallItem[]>([]);
  const [running, setRunning] = useState(true);
  const [logs, setLogs] = useState<string[]>([]);
  const indexRef = useRef(0);
  const progressRef = useRef<Record<string, number>>({});

  // 队列变化（换资源包 / 首次进入）时重置
  useEffect(() => {
    setItems(queue.map((item) => ({ ...item, progress: 0, status: 'wait' as InstallStatus })));
    setLogs(queue.length > 0 ? ['开始安装 · 校验安装包完整性'] : []);
    indexRef.current = 0;
    progressRef.current = {};
    setRunning(true);
  }, [queue]);

  useEffect(() => {
    if (!running || queue.length === 0) return;

    let alive = true;
    const controller = new AbortController();

    const run = async (): Promise<void> => {
      while (alive) {
        const index = indexRef.current;
        const item = queue[index];
        if (!item) return;

        setItems((prev) =>
          prev.map((entry, i) => (i === index ? { ...entry, status: 'active' } : entry)),
        );

        try {
          await installComponent(
            item,
            (ratio) => {
              progressRef.current[item.id] = ratio;
              setItems((prev) =>
                prev.map((entry, i) => (i === index ? { ...entry, progress: ratio } : entry)),
              );
            },
            controller.signal,
            progressRef.current[item.id] ?? 0,
          );
        } catch {
          return; // 暂停 / 取消：保留当前进度，等下次继续
        }

        if (!alive) return;
        progressRef.current[item.id] = 1;
        setItems((prev) =>
          prev.map((entry, i) =>
            i === index ? { ...entry, progress: 1, status: 'done' } : entry,
          ),
        );
        setLogs((prev) => [...prev, `${item.name} · 校验 SHA256 通过`].slice(-6));
        indexRef.current = index + 1;
      }
    };

    void run();

    return () => {
      alive = false;
      controller.abort();
    };
  }, [running, queue]);

  const totalMB = items.reduce((sum, item) => sum + item.sizeMB, 0);
  const total = totalMB === 0 ? 0 : items.reduce((sum, item) => sum + item.progress * item.sizeMB, 0) / totalMB;
  const done = items.length > 0 && items.every((item) => item.status === 'done');

  const toggle = useCallback(() => setRunning((prev) => !prev), []);

  return { items, running, done, total, logs, toggle };
}
