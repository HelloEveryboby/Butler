import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';

import { DEFAULT_SETTINGS, type AppSettings, type Conversation } from './types';

const SETTINGS_KEY = 'butler.mobile.settings.v1';
const CONVERSATIONS_KEY = 'butler.mobile.conversations.v1';
const REMOTE_TOKEN_KEY = 'butler.mobile.remote-token';
const STANDALONE_KEY = 'butler.mobile.standalone-key';

export async function loadSettings(): Promise<AppSettings> {
  const secureStoreAvailable = await SecureStore.isAvailableAsync();
  const [raw, remoteToken, standaloneApiKey] = await Promise.all([
    AsyncStorage.getItem(SETTINGS_KEY),
    secureStoreAvailable ? SecureStore.getItemAsync(REMOTE_TOKEN_KEY) : Promise.resolve(null),
    secureStoreAvailable ? SecureStore.getItemAsync(STANDALONE_KEY) : Promise.resolve(null),
  ]);
  let saved: Partial<AppSettings> = {};
  if (raw) {
    try {
      saved = JSON.parse(raw) as Partial<AppSettings>;
    } catch {
      saved = {};
    }
  }
  return {
    mode: saved.mode === 'standalone' ? 'standalone' : DEFAULT_SETTINGS.mode,
    remoteBaseUrl: typeof saved.remoteBaseUrl === 'string' ? saved.remoteBaseUrl : '',
    remoteToken: remoteToken ?? '',
    standaloneBaseUrl:
      typeof saved.standaloneBaseUrl === 'string'
        ? saved.standaloneBaseUrl
        : DEFAULT_SETTINGS.standaloneBaseUrl,
    standaloneApiKey: standaloneApiKey ?? '',
    standaloneModel:
      typeof saved.standaloneModel === 'string' && saved.standaloneModel
        ? saved.standaloneModel
        : DEFAULT_SETTINGS.standaloneModel,
  };
}

async function setSecret(key: string, value: string): Promise<void> {
  if (!(await SecureStore.isAvailableAsync())) {
    if (value) throw new Error('当前平台没有系统安全存储，请在 Android 或 iOS 上保存密钥。');
    return;
  }
  if (value) await SecureStore.setItemAsync(key, value);
  else await SecureStore.deleteItemAsync(key);
}

export async function saveSettings(settings: AppSettings): Promise<void> {
  const publicSettings = {
    mode: settings.mode,
    remoteBaseUrl: settings.remoteBaseUrl.trim(),
    standaloneBaseUrl: settings.standaloneBaseUrl.trim(),
    standaloneModel: settings.standaloneModel.trim(),
  };
  await Promise.all([
    AsyncStorage.setItem(SETTINGS_KEY, JSON.stringify(publicSettings)),
    setSecret(REMOTE_TOKEN_KEY, settings.remoteToken.trim()),
    setSecret(STANDALONE_KEY, settings.standaloneApiKey.trim()),
  ]);
}

export async function loadConversations(): Promise<Conversation[]> {
  const raw = await AsyncStorage.getItem(CONVERSATIONS_KEY);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as Conversation[]) : [];
  } catch {
    return [];
  }
}

export async function saveConversations(conversations: Conversation[]): Promise<void> {
  await AsyncStorage.setItem(CONVERSATIONS_KEY, JSON.stringify(conversations));
}
