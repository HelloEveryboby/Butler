import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { Notice } from '../../components/Notice';
import { Screen } from '../../components/Screen';
import { SegmentedControl } from '../../components/SegmentedControl';
import { Text } from '../../components/Text';
import { TextField } from '../../components/TextField';
import { KEYS, secure } from '../../lib/storage';
import {
  clearLlm,
  CoreClientError,
  getLlmStatus,
  saveLlm,
  type LlmStatus,
} from '../../services/coreClient';
import { PROVIDER_PRESETS, testModelConnection } from '../../services/keyTest';
import { useApp } from '../../state/AppProvider';
import { colors, layout, radius, space } from '../../theme/tokens';
import type { ModelSource } from '../../types';

type TestState =
  | { status: 'idle' }
  | { status: 'testing' }
  | { status: 'ok'; detail: string }
  | { status: 'fail'; detail: string };

export default function LlmSettingsScreen() {
  const router = useRouter();
  const { service, config, saveConfig } = useApp();
  const [source, setSource] = useState<ModelSource>(config.modelSource);
  const [model, setModel] = useState(config.model || PROVIDER_PRESETS[config.modelSource].model);
  const [apiKey, setApiKey] = useState('');
  const [status, setStatus] = useState<LlmStatus | null>(null);
  const [test, setTest] = useState<TestState>({ status: 'idle' });
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  useEffect(() => {
    void (async () => {
      const stored = await secure.get(KEYS.llmKey);
      if (stored) setApiKey(stored);
      if (!service.running) return;
      try {
        const next = await getLlmStatus();
        setStatus(next);
        const known = next.provider === 'ollama' ? 'local' : (next.provider as ModelSource);
        if (known in PROVIDER_PRESETS) {
          setSource(known);
          if (next.model) setModel(next.model);
        }
      } catch {
        // 读不到状态时仍允许在本机填写，稍后再保存。
      }
    })();
  }, [service.running]);

  const preset = PROVIDER_PRESETS[source];
  const cloud = source !== 'local';
  const baseUrl = status && source !== 'local' ? status.base_url || preset.baseUrl : preset.baseUrl;

  const changeSource = (next: ModelSource) => {
    setSource(next);
    setModel(PROVIDER_PRESETS[next].model);
    setTest({ status: 'idle' });
    setMessage(null);
  };

  const runTest = async () => {
    setTest({ status: 'testing' });
    const result = await testModelConnection({
      source,
      baseUrl: preset.baseUrl,
      key: cloud ? apiKey : undefined,
      model,
    });
    setTest(
      result.ok
        ? { status: 'ok', detail: `${result.detail} ${result.latencyMs} ms` }
        : { status: 'fail', detail: result.detail },
    );
  };

  const save = async () => {
    if (cloud && apiKey.trim().length < 8) {
      setMessage({ tone: 'danger', text: 'API Key 看起来不完整，至少需要 8 个字符。' });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      const result = await saveLlm({
        provider: source === 'local' ? 'ollama' : source,
        key: cloud ? apiKey.trim() : 'ollama-local',
        model: model.trim(),
      });
      if (!result.success) {
        throw new CoreClientError(result.error || '内核拒绝了这次修改');
      }
      if (cloud) await secure.set(KEYS.llmKey, apiKey.trim());
      saveConfig({ ...config, modelSource: source, model: model.trim(), baseUrl });
      setStatus(result.status ?? null);
      setMessage({ tone: 'success', text: '已写入内核配置，下一次对话立即生效。' });
    } catch (error) {
      setMessage({
        tone: 'danger',
        text: error instanceof Error ? error.message : '保存失败',
      });
    } finally {
      setSaving(false);
    }
  };

  const removeKey = () => {
    Alert.alert('清除这个服务商的密钥？', '清除后这个模型来源会暂时不可用，其他服务商不受影响。', [
      { text: '取消', style: 'cancel' },
      {
        text: '清除',
        style: 'destructive',
        onPress: () => {
          void (async () => {
            try {
              await clearLlm(source === 'local' ? 'ollama' : source);
              await secure.remove(KEYS.llmKey);
              setApiKey('');
              setStatus(null);
              setMessage({ tone: 'success', text: '密钥已清除。' });
            } catch (error) {
              setMessage({
                tone: 'danger',
                text: error instanceof Error ? error.message : '清除失败',
              });
            }
          })();
        },
      },
    ]);
  };

  return (
    <Screen edges={['top']}>
      <View style={styles.header}>
        <Pressable
          onPress={() => router.back()}
          accessibilityRole="button"
          accessibilityLabel="返回"
          style={({ pressed }) => [styles.back, { opacity: pressed ? 0.6 : 1 }]}
        >
          <Ionicons name="chevron-back" size={18} color={colors.ink} />
        </Pressable>
        <View style={styles.headerText}>
          <Text variant="label" color={colors.muted}>
            BUTLER · 模型
          </Text>
          <Text variant="heading">模型与密钥</Text>
        </View>
        <Badge
          label={status?.configured ? '已配置' : '未配置'}
          tone={status?.configured ? 'success' : 'warn'}
        />
      </View>

      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.inner}>
          {!service.running ? (
            <Notice tone="warn">内核离线，暂时无法读取或保存模型配置。</Notice>
          ) : null}
          {message ? <Notice tone={message.tone}>{message.text}</Notice> : null}

          <Card style={styles.card}>
            <Text variant="subheading">模型来源</Text>
            <SegmentedControl
              value={source}
              onChange={changeSource}
              options={[
                { value: 'local', label: '本地', hint: 'Ollama' },
                { value: 'deepseek', label: 'DeepSeek', hint: '云端' },
                { value: 'openai', label: 'OpenAI', hint: '云端' },
              ]}
            />
            {status ? (
              <Text variant="micro" color={colors.muted}>
                当前内核：{status.provider_label} · {status.model}
                {status.configured ? '' : ' · 还没有可用的密钥'}
              </Text>
            ) : null}
          </Card>

          <Card style={styles.card}>
            <TextField
              label={cloud ? 'API Key' : 'API Key（本地模型可留空）'}
              value={apiKey}
              onChangeText={setApiKey}
              placeholder={cloud ? 'sk-...' : '本地 Ollama 不需要真实密钥'}
              secureTextEntry
              editable={cloud}
              autoCapitalize="none"
              autoCorrect={false}
              hint="密钥只写入这台手机上的 Butler 内核，不上传到其他服务。"
            />
            <TextField
              label="模型名称"
              value={model}
              onChangeText={setModel}
              placeholder={preset.model}
              autoCapitalize="none"
              autoCorrect={false}
              mono
              hint={`服务地址：${preset.baseUrl}`}
            />
            <View style={styles.actions}>
              <Button
                label="保存到内核"
                onPress={() => void save()}
                loading={saving}
                disabled={!service.running}
                fullWidth
              />
            </View>
            <View style={styles.inlineActions}>
              <Button
                label="测试连通性"
                size="sm"
                variant="secondary"
                loading={test.status === 'testing'}
                onPress={() => void runTest()}
              />
              {status?.configured ? (
                <Button label="清除密钥" size="sm" variant="danger" onPress={removeKey} />
              ) : null}
            </View>
            {test.status === 'ok' ? <Notice tone="success">{test.detail}</Notice> : null}
            {test.status === 'fail' ? <Notice tone="danger">{test.detail}</Notice> : null}
          </Card>

          <Card tone="alt" style={styles.note}>
            <Text variant="small" color={colors.inkSoft}>
              本地模型走 Ollama，需要先在电脑或手机上启动 Ollama 服务。云端模型按调用计费，花费会出现在「今日」的账单里。
            </Text>
          </Card>
        </View>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.sm,
    paddingHorizontal: layout.gutter,
    paddingTop: space.lg,
    paddingBottom: space.md,
  },
  back: {
    width: 34,
    height: 34,
    borderRadius: radius.md,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.line,
  },
  headerText: {
    flex: 1,
    gap: 2,
  },
  content: {
    paddingHorizontal: layout.gutter,
    paddingBottom: space['4xl'],
  },
  inner: {
    width: '100%',
    maxWidth: layout.maxWidth,
    alignSelf: 'center',
    gap: space.lg,
  },
  card: {
    gap: space.md,
  },
  actions: {
    marginTop: space.xs,
  },
  inlineActions: {
    flexDirection: 'row',
    gap: space.sm,
  },
  note: {
    borderStyle: 'dashed',
  },
});
