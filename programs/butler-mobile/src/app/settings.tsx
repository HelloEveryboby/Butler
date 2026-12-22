import { useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { testRemoteConnection } from '@/lib/api';
import type { AppSettings } from '@/lib/types';
import { useButler } from '@/state/butler';
import { colors, spacing } from '@/theme';
import { Button, Card, Field, Notice, ScreenHeader } from '@/components/ui';

export default function SettingsScreen() {
  const { ready, settings, saveSettings } = useButler();
  if (!ready) {
    return (
      <SafeAreaView style={[styles.safeArea, styles.loading]}>
        <ActivityIndicator color={colors.accent} size="large" />
      </SafeAreaView>
    );
  }
  return <SettingsEditor settings={settings} saveSettings={saveSettings} />;
}

function SettingsEditor({
  settings,
  saveSettings,
}: {
  settings: AppSettings;
  saveSettings: (settings: AppSettings) => Promise<void>;
}) {
  const [draft, setDraft] = useState<AppSettings>(settings);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [notice, setNotice] = useState('');
  const [noticeTone, setNoticeTone] = useState<'success' | 'danger'>('success');

  const update = <K extends keyof AppSettings>(key: K, value: AppSettings[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
    setNotice('');
  };

  const save = async (next = draft) => {
    setSaving(true);
    setNotice('');
    try {
      await saveSettings(next);
      setNoticeTone('success');
      setNotice('设置已保存。密钥写入系统安全存储。');
    } catch (error) {
      setNoticeTone('danger');
      setNotice((error as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const connect = async () => {
    setTesting(true);
    setNotice('');
    try {
      await saveSettings(draft);
      const bootstrap = await testRemoteConnection(draft);
      setNoticeTone('success');
      setNotice(
        `已连接 Butler ${bootstrap.version}。${bootstrap.llm.provider_label || '当前模型'}：${bootstrap.llm.model}${bootstrap.llm.configured ? '' : '（尚未配置模型 Key）'}`,
      );
    } catch (error) {
      setNoticeTone('danger');
      setNotice((error as Error).message);
    } finally {
      setTesting(false);
    }
  };

  return (
    <SafeAreaView edges={['top']} style={styles.safeArea}>
      <ScreenHeader
        eyebrow="CONNECTIONS"
        title="设置"
        subtitle="远程服务与手机独立对话分别配置"
      />
      <ScrollView
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
      >
        {notice ? <Notice tone={noticeTone}>{notice}</Notice> : null}

        <View style={styles.section}>
          <Text style={styles.sectionIndex}>01</Text>
          <View style={styles.sectionHeading}>
            <Text style={styles.sectionTitle}>远程 Butler</Text>
            <Text style={styles.sectionDescription}>使用完整 Agent、技能、记忆和执行确认。</Text>
          </View>
          <Card style={styles.form}>
            <Field
              label="Butler 地址"
              onChangeText={(value) => update('remoteBaseUrl', value)}
              placeholder="https://192.168.1.10:5001"
              value={draft.remoteBaseUrl}
              keyboardType="url"
              hint="服务需监听手机可达的地址；生产环境请使用受信任的 HTTPS 证书。"
            />
            <Field
              label="访问令牌"
              onChangeText={(value) => update('remoteToken', value)}
              placeholder="butler open 使用的 Bearer Token"
              secureTextEntry
              value={draft.remoteToken}
            />
            <Button loading={testing} onPress={() => void connect()} variant="primary">
              保存并测试连接
            </Button>
          </Card>
        </View>

        <View style={styles.section}>
          <Text style={styles.sectionIndex}>02</Text>
          <View style={styles.sectionHeading}>
            <Text style={styles.sectionTitle}>手机独立对话</Text>
            <Text style={styles.sectionDescription}>支持 DeepSeek、OpenAI 等 OpenAI 兼容接口。</Text>
          </View>
          <Card style={styles.form}>
            <Field
              label="API 地址"
              onChangeText={(value) => update('standaloneBaseUrl', value)}
              placeholder="https://api.deepseek.com 或 https://api.openai.com/v1"
              value={draft.standaloneBaseUrl}
              keyboardType="url"
              hint="可填主机或 /v1 前缀，也可直接填完整的 /chat/completions 地址。"
            />
            <Field
              label="API Key"
              onChangeText={(value) => update('standaloneApiKey', value)}
              placeholder="只在手机与模型服务商之间使用"
              secureTextEntry
              value={draft.standaloneApiKey}
            />
            <Field
              label="模型名称"
              onChangeText={(value) => update('standaloneModel', value)}
              placeholder="deepseek-chat"
              value={draft.standaloneModel}
            />
            <Notice>独立模式没有 Butler 工具、电脑文件或系统控制权限。</Notice>
          </Card>
        </View>

        <Card style={styles.privacy}>
          <Text style={styles.privacyTitle}>数据与隐私</Text>
          <Text style={styles.privacyText}>
            对话历史保存在本机，不会写入独立模式的 API Key 存储。远程对话会发送给所连接的 Butler；独立对话会发送给所配置的模型服务商。
          </Text>
        </Card>

        <Button loading={saving} disabled={testing} onPress={() => void save()} variant="primary">
          保存全部设置
        </Button>
        <Text style={styles.version}>Butler Mobile 1.0.0 · Expo SDK 58</Text>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: colors.canvas, flex: 1 },
  loading: { alignItems: 'center', justifyContent: 'center' },
  content: { gap: spacing.xl, paddingHorizontal: spacing.xl, paddingBottom: 40 },
  section: { gap: spacing.md },
  sectionIndex: { color: colors.borderStrong, fontFamily: 'serif', fontSize: 28, fontWeight: '700' },
  sectionHeading: { gap: spacing.xs },
  sectionTitle: { color: colors.text, fontSize: 19, fontWeight: '700' },
  sectionDescription: { color: colors.textMuted, fontSize: 13, lineHeight: 20 },
  form: { gap: spacing.lg },
  privacy: { backgroundColor: colors.surfaceMuted, gap: spacing.sm },
  privacyTitle: { color: colors.text, fontSize: 14, fontWeight: '700' },
  privacyText: { color: colors.textMuted, fontSize: 12, lineHeight: 20 },
  version: { color: colors.textMuted, fontSize: 11, textAlign: 'center' },
});
