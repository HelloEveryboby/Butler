import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { Platform } from 'react-native';
import { defaultCoreUrl } from '../lib/packs';
import { KEYS, readJson, removeKey, secure, writeJson } from '../lib/storage';
import { configureCoreSession } from '../services/coreClient';
import { pingCore, resolveToken, startService } from '../services/coreService';
import { workspaceRoot } from '../services/downloader';
import { runtimeSearchPath } from '../services/runtimes';
import type { ButlerConfig, InstallSnapshot, ServiceRuntime } from '../types';

const DEFAULT_CONFIG: ButlerConfig = {
  modelSource: 'deepseek',
  baseUrl: 'https://api.deepseek.com/v1',
  model: 'deepseek-chat',
  workspaceDir: '',
  privacy: {
    localFirst: true,
    diagnostics: false,
    autoUpdate: true,
  },
};

interface AppContextValue {
  ready: boolean;
  onboardingComplete: boolean;
  step: number;
  install: InstallSnapshot | null;
  config: ButlerConfig;
  token?: string;
  service: ServiceRuntime;
  setStep: (step: number) => void;
  completeOnboarding: () => void;
  resetOnboarding: () => void;
  saveInstall: (snapshot: InstallSnapshot | null) => void;
  saveConfig: (config: ButlerConfig) => void;
  setService: (service: ServiceRuntime) => void;
  setToken: (token?: string) => void;
  refreshService: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [onboardingComplete, setOnboardingComplete] = useState(false);
  const [step, setStepState] = useState(0);
  const [install, setInstall] = useState<InstallSnapshot | null>(null);
  const [config, setConfig] = useState<ButlerConfig>(DEFAULT_CONFIG);
  const [token, setTokenState] = useState<string | undefined>();
  const [service, setService] = useState<ServiceRuntime>({
    running: false,
    url: defaultCoreUrl(),
    embedded: false,
  });

  useEffect(() => {
    let mounted = true;
    (async () => {
      const [savedComplete, savedStep, savedInstall, savedConfig, savedToken] = await Promise.all([
        readJson<boolean>(KEYS.onboardingComplete, false),
        readJson<number>(KEYS.onboardingStep, 0),
        readJson<InstallSnapshot | null>(KEYS.install, null),
        readJson<ButlerConfig>(KEYS.config, DEFAULT_CONFIG),
        resolveToken(),
      ]);
      if (!mounted) return;

      const nextConfig: ButlerConfig = {
        ...DEFAULT_CONFIG,
        ...savedConfig,
        privacy: { ...DEFAULT_CONFIG.privacy, ...(savedConfig?.privacy ?? {}) },
        workspaceDir: savedConfig?.workspaceDir || workspaceRoot(),
      };
      setOnboardingComplete(savedComplete);
      setStepState(typeof savedStep === 'number' ? savedStep : 0);
      setInstall(savedInstall);
      setConfig(nextConfig);
      setTokenState(savedToken);
      configureCoreSession({ token: savedToken, baseUrl: defaultCoreUrl() });

      const health = await pingCore();
      if (!mounted) return;
      setService({
        running: health?.status === 'ok',
        url: defaultCoreUrl(),
        token: savedToken,
        embedded: false,
        detail: health?.status === 'ok' ? '已连接到本机内核。' : undefined,
      });
      setReady(true);

      // Android 上内嵌内核随应用启动；失败不阻塞主界面，环境页可以手动重试。
      if (savedComplete && health?.status !== 'ok' && Platform.OS === 'android') {
        const runtime = await startService({
          workspace: nextConfig.workspaceDir || workspaceRoot(),
          config: nextConfig,
          token: savedToken,
          runtimePath: await runtimeSearchPath(nextConfig.workspaceDir || workspaceRoot()),
        });
        if (!mounted) return;
        setService(runtime);
        if (runtime.token) {
          setTokenState(runtime.token);
          configureCoreSession({ token: runtime.token });
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  const setStep = useCallback((next: number) => {
    setStepState(next);
    void writeJson(KEYS.onboardingStep, next);
  }, []);

  const completeOnboarding = useCallback(() => {
    setOnboardingComplete(true);
    void writeJson(KEYS.onboardingComplete, true);
    void removeKey(KEYS.onboardingStep);
  }, []);

  const resetOnboarding = useCallback(() => {
    setOnboardingComplete(false);
    setStepState(0);
    void writeJson(KEYS.onboardingComplete, false);
    void writeJson(KEYS.onboardingStep, 0);
  }, []);

  const saveInstall = useCallback((snapshot: InstallSnapshot | null) => {
    setInstall(snapshot);
    if (snapshot) {
      void writeJson(KEYS.install, snapshot);
    } else {
      void removeKey(KEYS.install);
    }
  }, []);

  const saveConfig = useCallback((next: ButlerConfig) => {
    setConfig(next);
    void writeJson(KEYS.config, next);
  }, []);

  const setToken = useCallback((next?: string) => {
    setTokenState(next);
    if (next) {
      void secure.set(KEYS.token, next);
      configureCoreSession({ token: next });
    } else {
      void secure.remove(KEYS.token);
      configureCoreSession({ token: undefined });
    }
  }, []);

  const refreshService = useCallback(async () => {
    const health = await pingCore();
    const currentToken = (await resolveToken()) ?? token;
    if (currentToken && currentToken !== token) {
      setTokenState(currentToken);
      configureCoreSession({ token: currentToken });
    }
    setService((previous) => ({
      ...previous,
      running: health?.status === 'ok',
      url: defaultCoreUrl(),
      token: currentToken,
      detail: health?.status === 'ok' ? '已连接到本机内核。' : '内核未响应 /healthz。',
    }));
  }, [token]);

  const value = useMemo<AppContextValue>(
    () => ({
      ready,
      onboardingComplete,
      step,
      install,
      config,
      token,
      service,
      setStep,
      completeOnboarding,
      resetOnboarding,
      saveInstall,
      saveConfig,
      setService,
      setToken,
      refreshService,
    }),
    [
      ready,
      onboardingComplete,
      step,
      install,
      config,
      token,
      service,
      setStep,
      completeOnboarding,
      resetOnboarding,
      saveInstall,
      saveConfig,
      setToken,
      refreshService,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const context = useContext(AppContext);
  if (!context) throw new Error('useApp 必须在 AppProvider 内使用');
  return context;
}

export { DEFAULT_CONFIG };
