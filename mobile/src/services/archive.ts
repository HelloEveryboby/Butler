import { fromByteArray, toByteArray } from 'base64-js';
import * as FileSystem from 'expo-file-system/legacy';
import { unzipSync } from 'fflate';
import { Platform } from 'react-native';

function safeRelativePath(path: string): string | null {
  const normalized = path.replace(/\\/g, '/').replace(/^\/+/, '');
  if (!normalized || normalized.includes('..')) return null;
  if (normalized.startsWith('__MACOSX/')) return null;
  return normalized;
}

export async function extractZipInto(zipUri: string, workspace: string): Promise<number> {
  if (Platform.OS === 'web') return 0;
  const base64 = await FileSystem.readAsStringAsync(zipUri, {
    encoding: FileSystem.EncodingType.Base64,
  });
  const bytes = toByteArray(base64);
  const entries = unzipSync(bytes);
  const names = Object.keys(entries);
  for (const name of names) {
    const relative = safeRelativePath(name);
    if (!relative) continue;
    const target = `${workspace.replace(/\/+$/, '')}/${relative}`;
    if (name.endsWith('/')) {
      await FileSystem.makeDirectoryAsync(target, { intermediates: true });
      continue;
    }
    const parent = target.slice(0, target.lastIndexOf('/'));
    await FileSystem.makeDirectoryAsync(parent, { intermediates: true });
    await FileSystem.writeAsStringAsync(target, fromByteArray(entries[name]), {
      encoding: FileSystem.EncodingType.Base64,
    });
  }
  return names.length;
}
