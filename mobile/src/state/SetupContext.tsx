import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';

import type { PlanId, QueueItem, SetupConfig } from '../types';

/**
 * 初始化流程的共享状态：只在 setup 阶段使用。
 * 真实工程里这里可以接 AsyncStorage / MMKV 做断点续装；
 * 骨架阶段保留内存态，重启应用会重新走一遍安装演示。
 */

export const DEFAULT_CONFIG: SetupConfig = {
  provider: 'local',
  model: 'qwen2.5-7b-instruct',
  workDir: '~/Butler/data',
  token: 'btlr_5f2c9a71d3',
  blockExternal: true,
  localOnly: true,
};

interface SetupContextValue {
  /** 初始化完成 → 根导航切到主界面 */
  completed: boolean;
  planId: PlanId;
  /** 已选资源包的组件清单，Done 页拿来做摘要 */
  queue: QueueItem[];
  config: SetupConfig;
  setPlan: (id: PlanId, queue: QueueItem[]) => void;
  updateConfig: (patch: Partial<SetupConfig>) => void;
  complete: () => void;
}

const SetupContext = createContext<SetupContextValue | null>(null);

export function SetupProvider({ children }: { children: React.ReactNode }): React.JSX.Element {
  const [completed, setCompleted] = useState(false);
  const [planId, setPlanId] = useState<PlanId>('standard');
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [config, setConfig] = useState<SetupConfig>(DEFAULT_CONFIG);

  const setPlan = useCallback((id: PlanId, nextQueue: QueueItem[]) => {
    setPlanId(id);
    setQueue(nextQueue);
  }, []);

  const updateConfig = useCallback((patch: Partial<SetupConfig>) => {
    setConfig((prev) => ({ ...prev, ...patch }));
  }, []);

  const complete = useCallback(() => setCompleted(true), []);

  const value = useMemo<SetupContextValue>(
    () => ({ completed, planId, queue, config, setPlan, updateConfig, complete }),
    [completed, planId, queue, config, setPlan, updateConfig, complete],
  );

  return <SetupContext.Provider value={value}>{children}</SetupContext.Provider>;
}

export function useSetup(): SetupContextValue {
  const value = useContext(SetupContext);
  if (!value) throw new Error('useSetup must be used inside <SetupProvider>');
  return value;
}
