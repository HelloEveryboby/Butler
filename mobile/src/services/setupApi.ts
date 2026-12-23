import { CHECKS, ENVIRONMENT, PLANS, QUEUE } from '../data/mock';
import type {
  CheckResult,
  EnvironmentInfo,
  Plan,
  PlanId,
  Provider,
  QueueItem,
  SetupConfig,
} from '../types';

/**
 * 所有“后端”都在这一个文件里。
 * 现在返回演示数据，但函数签名 = 目标接口契约；接真实后端时只替换函数体，
 * 页面（screens）一行都不用改。
 */

export const delay = (ms: number): Promise<void> =>
  new Promise((resolve) => setTimeout(resolve, ms));

/** GET /api/setup/checks —— 逐项探测运行环境 */
export async function runEnvChecks(): Promise<CheckResult[]> {
  await delay(1100);
  // TODO: 换成真实探测（运行时版本、端口、磁盘、镜像连通性、权限）
  return CHECKS.map((check) => ({ ...check }));
}

/** POST /api/setup/checks/:id/fix —— 自动修复单项问题 */
export async function fixCheck(id: string): Promise<CheckResult> {
  await delay(900);
  const found = CHECKS.find((check) => check.id === id);
  if (!found) throw new Error(`unknown check: ${id}`);
  // TODO: 换成真实修复动作（拉起网关、申请权限…）
  return {
    ...found,
    state: 'ok',
    detail: '127.0.0.1:8787 · 已启动并监听',
    action: undefined,
  };
}

/** GET /api/setup/plans —— 可选资源包 */
export async function getPlans(): Promise<Plan[]> {
  await delay(180);
  return PLANS.map((plan) => ({ ...plan, items: [...plan.items] }));
}

/** GET /api/setup/queue?plan=standard —— 该资源包的安装清单 */
export async function getQueue(plan: PlanId): Promise<QueueItem[]> {
  await delay(220);
  return QUEUE[plan].map((item) => ({ ...item }));
}

/**
 * 下载并安装单个组件。
 * 真实实现应改成 SSE / WebSocket 进度流；这里的参数形状保持不变即可。
 * @param startAt 断点续传起点（0~1），暂停后继续时传入已完成的进度
 */
export function installComponent(
  item: QueueItem,
  onProgress: (ratio: number) => void,
  signal?: AbortSignal,
  startAt = 0,
): Promise<void> {
  const duration = 900 + item.sizeMB * 3;
  const startedAt = Date.now();

  return new Promise((resolve, reject) => {
    const cleanup = (): void => {
      clearInterval(timer);
    };

    const tick = (): void => {
      if (signal?.aborted) {
        cleanup();
        reject(new Error('aborted'));
        return;
      }
      const ratio = Math.min(1, startAt + ((Date.now() - startedAt) / duration) * (1 - startAt));
      onProgress(ratio);
      if (ratio >= 1) {
        cleanup();
        resolve();
      }
    };

    const timer = setInterval(tick, 100);
    signal?.addEventListener('abort', () => {
      cleanup();
      reject(new Error('aborted'));
    });
    tick();
  });
}

/** POST /api/setup/config/validate —— 校验模型密钥是否可用 */
export async function validateModelKey(
  provider: Provider,
  key: string,
): Promise<{ ok: boolean; message: string }> {
  await delay(650);
  // TODO: 换成真实连通性测试
  if (provider === 'local') {
    return { ok: true, message: '本地模型不需要密钥' };
  }
  const ok = key.trim().length >= 8 && key.trim().startsWith('sk-');
  return {
    ok,
    message: ok ? '密钥格式正确，连通性测试通过' : '密钥需以 sk- 开头，且至少 8 位',
  };
}

/** POST /api/setup/finish —— 写入配置、注册服务 */
export async function finishSetup(_config: SetupConfig): Promise<{ done: true }> {
  await delay(800);
  // TODO: 换成真实写入（config.yaml + 服务注册 + 首次自检），届时用上 _config
  return { done: true };
}

/** GET /api/env —— 当前环境与已装组件 */
export async function getEnvironment(): Promise<EnvironmentInfo> {
  await delay(280);
  return { ...ENVIRONMENT, components: ENVIRONMENT.components.map((item) => ({ ...item })) };
}

/** POST /api/env/check —— 主界面里的“重新体检” */
export async function recheckEnvironment(): Promise<{ health: string; at: string }> {
  await delay(1200);
  // TODO: 换成真实自检
  return { health: '6 / 6', at: '刚刚' };
}
