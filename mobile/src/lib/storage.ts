import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const memory = new Map<string, string>();

export async function readJson<T>(key: string, fallback: T): Promise<T> {
  try {
    const raw = await AsyncStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export async function writeJson(key: string, value: unknown): Promise<void> {
  try {
    await AsyncStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 存储失败不影响当前会话
  }
}

export async function removeKey(key: string): Promise<void> {
  try {
    await AsyncStorage.removeItem(key);
  } catch {
    // ignore
  }
}

export const secure = {
  async get(key: string): Promise<string | null> {
    if (Platform.OS === 'web') {
      return memory.get(key) ?? globalThis.localStorage?.getItem(key) ?? null;
    }
    try {
      return await SecureStore.getItemAsync(key);
    } catch {
      return null;
    }
  },
  async set(key: string, value: string): Promise<void> {
    if (Platform.OS === 'web') {
      memory.set(key, value);
      try {
        globalThis.localStorage?.setItem(key, value);
      } catch {
        // ignore quota errors
      }
      return;
    }
    try {
      await SecureStore.setItemAsync(key, value);
    } catch {
      // ignore
    }
  },
  async remove(key: string): Promise<void> {
    if (Platform.OS === 'web') {
      memory.delete(key);
      try {
        globalThis.localStorage?.removeItem(key);
      } catch {
        // ignore
      }
      return;
    }
    try {
      await SecureStore.deleteItemAsync(key);
    } catch {
      // ignore
    }
  },
};

export const KEYS = {
  onboardingComplete: 'butler.onboarding.complete.v1',
  onboardingStep: 'butler.onboarding.step.v1',
  install: 'butler.install.v1',
  config: 'butler.config.v1',
  packBaseUrl: 'butler.pack.base.v1',
  packSelected: 'butler.pack.selected.v1',
  token: 'butler.api.token.v1',
  llmKey: 'butler.llm.key.v1',
} as const;
