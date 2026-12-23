import NetInfo from '@react-native-community/netinfo';
import * as Battery from 'expo-battery';
import * as Device from 'expo-device';
import * as FileSystem from 'expo-file-system/legacy';
import * as IntentLauncher from 'expo-intent-launcher';
import * as Notifications from 'expo-notifications';
import { Linking, Platform } from 'react-native';
import type { EnvironmentCheck, FixKind } from '../types';
import { formatBytes } from '../lib/format';

const GB = 1024 ** 3;
const MB = 1024 ** 2;

type Probe = {
  freeBytes: number | null;
  totalMemory: number | null;
  online: boolean;
  metered: boolean;
  networkLabel: string;
  batteryLevel: number | null;
  charging: boolean;
  notifications: 'granted' | 'denied' | 'undetermined' | 'unknown';
  androidVersion: number | null;
  abis: string[];
};

async function probe(): Promise<Probe> {
  const result: Probe = {
    freeBytes: null,
    totalMemory: null,
    online: true,
    metered: false,
    networkLabel: '未知',
    batteryLevel: null,
    charging: false,
    notifications: 'unknown',
    androidVersion: null,
    abis: [],
  };

  if (Platform.OS === 'web') {
    try {
      const estimate = await navigator.storage?.estimate?.();
      if (estimate) {
        result.freeBytes = Math.max(0, (estimate.quota ?? 0) - (estimate.usage ?? 0));
      }
    } catch {
      // 浏览器不支持存储配额
    }
    if (typeof navigator !== 'undefined') {
      result.online = navigator.onLine;
      const connection = (navigator as Navigator & {
        connection?: { effectiveType?: string; type?: string; saveData?: boolean };
      }).connection;
      if (connection?.effectiveType) {
        result.networkLabel = `${connection.effectiveType.toUpperCase()} 网络`;
        result.metered = connection.effectiveType === '2g' || connection.effectiveType === '3g';
      } else {
        result.networkLabel = result.online ? '浏览器网络' : '离线';
      }
      if (typeof Notification !== 'undefined') {
        result.notifications =
          Notification.permission === 'granted'
            ? 'granted'
            : Notification.permission === 'denied'
              ? 'denied'
              : 'undetermined';
      }
      result.abis = [(navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform || 'web'];
      result.totalMemory =
        typeof (navigator as Navigator & { deviceMemory?: number }).deviceMemory === 'number'
          ? ((navigator as Navigator & { deviceMemory?: number }).deviceMemory as number) * GB
          : null;
    }
    return result;
  }

  try {
    result.freeBytes = FileSystem.getFreeDiskStorageAsync
      ? await FileSystem.getFreeDiskStorageAsync()
      : null;
  } catch {
    // 读取失败按未知处理
  }

  result.totalMemory = Device.totalMemory ?? null;
  result.abis = Device.supportedCpuArchitectures ?? [];

  try {
    const net = await NetInfo.fetch();
    result.online = net.isConnected !== false;
    result.metered = net.type === 'cellular';
    result.networkLabel =
      net.type === 'wifi'
        ? 'Wi-Fi'
        : net.type === 'cellular'
          ? '移动网络'
          : net.type === 'ethernet'
            ? '有线网络'
            : net.type === 'none'
              ? '离线'
              : '未知网络';
  } catch {
    // 保持默认值
  }

  try {
    const power = await Battery.getPowerStateAsync();
    result.batteryLevel = power.batteryLevel >= 0 ? power.batteryLevel : null;
    result.charging = power.batteryState === Battery.BatteryState.CHARGING;
  } catch {
    // 模拟器可能不支持电池状态
  }

  try {
    const permission = await Notifications.getPermissionsAsync();
    result.notifications = permission.granted
      ? 'granted'
      : permission.canAskAgain
        ? 'undetermined'
        : 'denied';
  } catch {
    // 部分设备不支持通知权限查询
  }

  if (Platform.OS === 'android') {
    result.androidVersion = typeof Platform.Version === 'number' ? Platform.Version : null;
  }

  return result;
}

function checkStorage(value: Probe): EnvironmentCheck {
  const free = value.freeBytes;
  let status: EnvironmentCheck['status'] = 'warn';
  let detail = '无法读取可用空间；安装前请在系统设置里确认至少留出 3.4 GB。';
  if (free !== null) {
    if (free < 800 * MB) {
      status = 'fail';
      detail = '可用空间不足 800 MB，连轻量包也放不下。清理缓存或卸载不用的应用后再试。';
    } else if (free < 3.4 * GB) {
      status = 'warn';
      detail = '可以装轻量包；完整包需要约 3.4 GB。建议先清理空间。';
    } else {
      status = 'pass';
      detail = '空间足够安装完整资源包。';
    }
  }
  return {
    id: 'storage',
    title: '可用存储',
    detail,
    measured: free !== null ? formatBytes(free, 1) : '未知',
    status,
    blocking: true,
    fix: status === 'pass' ? undefined : { kind: 'clear_cache', label: '清理应用缓存' },
  };
}

function checkMemory(value: Probe): EnvironmentCheck {
  const memory = value.totalMemory;
  let status: EnvironmentCheck['status'] = 'warn';
  let detail = '无法读取物理内存；低于 2 GB 的设备可能无法稳定运行内核。';
  if (memory !== null) {
    if (memory < 2 * GB) {
      status = 'fail';
      detail = '物理内存低于 2 GB，内核与模型可能被系统频繁回收。';
    } else if (memory < 4 * GB) {
      status = 'warn';
      detail = '内存偏紧，建议只安装轻量包，并关闭后台大应用。';
    } else {
      status = 'pass';
      detail = '内存可以支撑本地内核与基础模型。';
    }
  }
  return {
    id: 'memory',
    title: '运行内存',
    detail,
    measured: memory !== null ? formatBytes(memory, 0) : '未知',
    status,
    blocking: true,
    fix: status === 'pass' ? undefined : { kind: 'open_settings', label: '查看后台应用' },
  };
}

function checkNetwork(value: Probe): EnvironmentCheck {
  let status: EnvironmentCheck['status'] = value.online ? 'pass' : 'fail';
  let detail = value.online
    ? `已连接 ${value.networkLabel}。资源包会从资源服务器下载。`
    : '当前没有网络，无法下载资源包。';
  if (value.online && value.metered) {
    status = 'warn';
    detail = '正在使用移动网络，安装会消耗较多流量，建议切到 Wi-Fi。';
  }
  return {
    id: 'network',
    title: '网络连接',
    detail,
    measured: value.networkLabel,
    status,
    blocking: true,
    fix: status === 'pass' ? undefined : { kind: 'open_settings', label: '打开网络设置' },
  };
}

function checkBattery(value: Probe): EnvironmentCheck {
  const level = value.batteryLevel;
  let status: EnvironmentCheck['status'] = 'warn';
  let detail = '无法读取电量；安装期间请保持充电或电量充足。';
  if (level !== null) {
    if (level < 0.15 && !value.charging) {
      status = 'warn';
      detail = '电量低于 15%，安装中如果系统休眠可能中断下载。';
    } else {
      status = 'pass';
      detail = value.charging ? '正在充电，适合执行安装。' : '电量可以完成安装。';
    }
  }
  return {
    id: 'battery',
    title: '电量与充电',
    detail,
    measured: level !== null ? `${Math.round(level * 100)}%` : '未知',
    status,
    blocking: false,
    fix: status === 'warn' ? { kind: 'open_battery', label: '打开电池设置' } : undefined,
  };
}

function checkNotifications(value: Probe): EnvironmentCheck {
  let status: EnvironmentCheck['status'] = 'pass';
  let detail = '通知已开启，任务完成或需要确认时能提醒你。';
  if (value.notifications === 'denied') {
    status = 'warn';
    detail = '通知被关闭。不影响安装，但任务需要你确认时不会弹出提醒。';
  } else if (value.notifications === 'undetermined') {
    status = 'warn';
    detail = '还没授权通知。建议开启，安装完成后能收到任务状态。';
  } else if (value.notifications === 'unknown') {
    status = 'warn';
    detail = '当前环境无法查询通知权限；可以稍后在系统设置里开启。';
  }
  return {
    id: 'notifications',
    title: '通知权限',
    detail,
    measured:
      value.notifications === 'granted'
        ? '已开启'
        : value.notifications === 'denied'
          ? '已关闭'
          : '未授权',
    status,
    blocking: false,
    fix: status === 'warn' ? { kind: 'request_notifications', label: '请求通知权限' } : undefined,
  };
}

function checkSystem(value: Probe): EnvironmentCheck {
  if (Platform.OS === 'web') {
    return {
      id: 'system',
      title: '系统兼容',
      detail: 'Web 预览环境。Android dev build 会检查系统版本与 CPU 架构。',
      measured: 'Web',
      status: 'pass',
      blocking: true,
    };
  }
  const version = value.androidVersion;
  const abiOk = value.abis.some((abi) => /arm64|aarch64|x86_64/.test(abi.toLowerCase()));
  if (Platform.OS !== 'android') {
    return {
      id: 'system',
      title: '系统兼容',
      detail: '当前平台不是 Android；本项目以 Android 为优先平台。',
      measured: Platform.OS,
      status: 'warn',
      blocking: false,
    };
  }
  if (version !== null && version < 8) {
    return {
      id: 'system',
      title: '系统兼容',
      detail: 'Android 8.0 以下无法运行本版内嵌 Python 内核，请升级系统。',
      measured: `Android ${version}`,
      status: 'fail',
      blocking: true,
      fix: { kind: 'open_update', label: '打开系统更新' },
    };
  }
  if (!abiOk && value.abis.length > 0) {
    return {
      id: 'system',
      title: '系统兼容',
      detail: `当前 CPU 架构为 ${value.abis.join(' / ')}，内嵌内核需要 arm64-v8a 或 x86_64。`,
      measured: value.abis[0],
      status: 'fail',
      blocking: true,
      fix: { kind: 'open_settings', label: '查看设备信息' },
    };
  }
  return {
    id: 'system',
    title: '系统兼容',
    detail:
      version !== null && version < 12
        ? '系统版本偏旧，后台任务可能被限制；核心功能可用。'
        : '系统版本与 CPU 架构满足内嵌内核要求。',
    measured: version !== null ? `Android ${version}` : 'Android',
    status: version !== null && version < 12 ? 'warn' : 'pass',
    blocking: true,
    fix:
      version !== null && version < 12
        ? { kind: 'open_update', label: '检查系统更新' }
        : undefined,
  };
}

export async function runEnvironmentChecks(): Promise<EnvironmentCheck[]> {
  const value = await probe();
  return [
    checkStorage(value),
    checkMemory(value),
    checkNetwork(value),
    checkBattery(value),
    checkNotifications(value),
    checkSystem(value),
  ];
}

export async function applyEnvironmentFix(kind: FixKind): Promise<string> {
  switch (kind) {
    case 'clear_cache': {
      if (Platform.OS === 'web') {
        try {
          sessionStorage.clear();
          if ('caches' in globalThis) {
            const keys = await caches.keys();
            await Promise.all(keys.map((key) => caches.delete(key)));
          }
          return '已清理浏览器缓存。';
        } catch {
          return '浏览器不允许清理缓存，请在设置中手动清理。';
        }
      }
      const cache = `${FileSystem.cacheDirectory}butler-downloads`;
      try {
        await FileSystem.deleteAsync(cache, { idempotent: true });
        await FileSystem.makeDirectoryAsync(cache, { intermediates: true });
        return '已清理应用缓存。';
      } catch {
        return '清理缓存失败，请到系统设置里手动清理。';
      }
    }
    case 'request_notifications': {
      if (Platform.OS === 'web') {
        if (typeof Notification === 'undefined') return '当前浏览器不支持通知。';
        const result = await Notification.requestPermission();
        return result === 'granted' ? '通知已开启。' : '通知未开启，可稍后在浏览器设置里修改。';
      }
      const result = await Notifications.requestPermissionsAsync();
      return result.granted ? '通知已开启。' : '通知未开启，可稍后在系统设置里修改。';
    }
    case 'open_battery': {
      if (Platform.OS === 'android') {
        try {
          await IntentLauncher.startActivityAsync(
            IntentLauncher.ActivityAction.IGNORE_BATTERY_OPTIMIZATION_SETTINGS,
          );
          return '已打开电池优化设置。';
        } catch {
          await Linking.openSettings();
          return '已打开系统设置。';
        }
      }
      await Linking.openSettings();
      return '已打开系统设置。';
    }
    case 'open_update': {
      if (Platform.OS === 'android') {
        try {
          await IntentLauncher.startActivityAsync('android.settings.SYSTEM_UPDATE_SETTINGS');
          return '已打开系统更新设置。';
        } catch {
          await Linking.openSettings();
          return '已打开系统设置。';
        }
      }
      await Linking.openSettings();
      return '已打开系统设置。';
    }
    case 'open_settings':
      await Linking.openSettings();
      return '已打开系统设置。';
    default:
      return '无需处理。';
  }
}
