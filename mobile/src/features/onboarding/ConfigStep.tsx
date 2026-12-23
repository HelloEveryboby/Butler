import { Ionicons } from '@expo/vector-icons';
import * as Clipboard from 'expo-clipboard';
import { useEffect, useState } from 'react';
import { Alert, Pressable, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { SegmentedControl } from '../../components/SegmentedControl';
import { SwitchRow } from '../../components/SwitchRow';
import { Text } from '../../components/Text';
import { TextField } from '../../components/TextField';
import { maskToken } from '../../lib/format';
import { KEYS, secure } from '../../lib/storage';
import { CoreClientError, saveLlm } from '../../services/coreClient';
import { PROVIDER_PRESETS, testModelConnection } from '../../services/keyTest';
import { resolveToken } from '../../services/coreService';
import { colors, radius, space } from '../../theme/tokens';
import type { ButlerConfig, ModelSource, PrivacySettings, ServiceRuntime } from '../../types';

interface Props {
  config: ButlerConfig;
  token?: string;
  service: ServiceRuntime;
  onSave: (config: ButlerConfig) => void;
  onToken: (token?: string) => void;
  onNext: () => void;
  onBack: () => void;
}

type TestState =
  | { status: 'idle' }
  | { status: 'testing' }
  | { status: 'ok'; detail: string }
  | { status: 'fail'; detail: string };

export function ConfigStep({
  config,
  token,
  service,
  onSave,
  onToken,
  onNext,
  onBack,
}: Props) {
  const [source, setSource] = useState<ModelSource>(config.modelSource);
  const [baseUrl, setBaseUrl] = useState(
    config.baseUrl || PROVIDER_PRESETS[config.modelSource].baseUrl,
  );
  const [model, setModel] = useState(config.model || PROVIDER_PRESETS[config.modelSource].model);
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [workspaceDir, setWorkspaceDir] = useState(config.workspaceDir);
  const [privacy, setPrivacy] = useState<PrivacySettings>(config.privacy);
  const [test, setTest] = useState<TestState>({ status: 'idle' });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      const stored = await secure.get(KEYS.llmKey);
      if (stored) setApiKey(stored);
    })();
  }, []);

  const changeSource = (next: ModelSource) => {
    setSource(next);
    setBaseUrl(PROVIDER_PRESETS[next].baseUrl);
    setModel(PROVIDER_PRESETS[next].model);
    setTest({ status: 'idle' });
  };

  const runTest = async () => {
    setTest({ status: 'testing' });
    const result = await testModelConnection({ source, baseUrl, key: apiKey, model });
    setTest(
      result.ok
        ? { status: 'ok', detail: `${result.detail} ${result.latencyMs} ms` }
        : { status: 'fail', detail: result.detail },
    );
  };

  const copyToken = async () => {
    if (!token) {
      Alert.alert('还没有令牌', '内核启动后会自动生成访问令牌。');
      return;
    }
    await Clipboard.setStringAsync(token);
    Alert.alert('已复制', '访问令牌已复制到剪贴板，请只保存在可信设备上。');
  };

  const refreshToken = async () => {
    const next = await resolveToken();
    onToken(next);
    Alert.alert(next ? '已刷新' : '没有读到令牌', next ? '令牌已更新。' : '请先启动内核。');
  };

  const cloud = source !== 'local';
  const keyMissing = cloud && apiKey.trim().length < 8;
  const canSave = model.trim().length > 0 && workspaceDir.trim().length > 0 && !keyMissing;

  const buildConfig = (): ButlerConfig => ({
    modelSource: source,
    baseUrl: baseUrl.trim(),
    model: model.trim(),
    workspaceDir: workspaceDir.trim(),
    privacy,
    configuredAt: Date.now(),
  });

  const persistAndContinue = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const nextConfig = buildConfig();
      if (cloud) {
        const result = await saveLlm({
          provider: source,
          key: apiKey.trim(),
          model: nextConfig.model,
        });
        if (!result.success) {
          throw new CoreClientError(result.error || '内核拒绝了这次模型配置');
        }
        await secure.set(KEYS.llmKey, apiKey.trim());
      } else {
        // 内核的 ollama provider 要求 key 非空；本地 Ollama 不需要真实 key。
        const result = await saveLlm({
          provider: 'ollama',
          key: 'ollama-local',
          model: nextConfig.model,
        });
        if (!result.success) {
          throw new CoreClientError(result.error || '内核拒绝了本地模型配置');
        }
      }
      onToken(token);
      onSave(nextConfig);
      onNext();
    } catch (error) {
      setSaveError(
        error instanceof Error
          ? `${error.message}。配置仍保存在本机，可稍后在内核运行时重试。`
          : '保存失败',
      );
      onSave(buildConfig());
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <View style={styles.head}>
        <Text variant="display">最后，把模型接上</Text>
        <Text variant="body" color={colors.inkSoft}>
          这些是启动管家前必须确认的几项。密钥只写入本机内核的配置文件，不会回传给我们。
        </Text>
      </View>

      {!service.running ? (
        <Card tone="alt" style={styles.warnCard}>
          <Text variant="small" color={colors.warn}>
            内核当前没有响应。模型配置仍可保存到本机，但需要内核启动后才能生效。
          </Text>
        </Card>
      ) : null}

      <Card style={styles.section}>
        <View style={styles.sectionHead}>
          <Text variant="subheading">模型来源</Text>
          <Badge
            label={service.running ? '内核在线' : '内核离线'}
            tone={service.running ? 'success' : 'warn'}
          />
        </View>
        <SegmentedControl
          value={source}
          onChange={changeSource}
          options={[
            { value: 'local', label: '本地', hint: 'Ollama' },
            { value: 'deepseek', label: 'DeepSeek', hint: '云端' },
            { value: 'openai', label: 'OpenAI', hint: '云端' },
          ]}
        />
        {cloud ? (
          <>
            <TextField
              label="API Key"
              value={apiKey}
              onChangeText={setApiKey}
              placeholder={source === 'deepseek' ? 'sk-...' : 'sk-...'}
              secureTextEntry={!showKey}
              autoCapitalize="none"
              autoCorrect={false}
              mono
              right={
                <Pressable
                  onPress={() => setShowKey((value) => !value)}
                  hitSlop={8}
                  accessibilityRole="button"
                >
                  <Ionicons
                    name={showKey ? 'eye-off-outline' : 'eye-outline'}
                    size={18}
                    color={colors.muted}
                  />
                </Pressable>
              }
              hint="密钥只保存在本机；保存时会写入内核的 .env（权限 0600）。"
            />
            <View style={styles.inlineRow}>
              <Button
                label="测试连通性"
                variant="secondary"
                size="sm"
                loading={test.status === 'testing'}
                onPress={() => void runTest()}
                disabled={apiKey.trim().length === 0}
              />
              {test.status === 'ok' ? (
                <Text variant="micro" color={colors.success} style={styles.testText}>
                  {test.detail}
                </Text>
              ) : test.status === 'fail' ? (
                <Text variant="micro" color={colors.danger} style={styles.testText}>
                  {test.detail}
                </Text>
              ) : (
                <Text variant="micro" color={colors.muted} style={styles.testText}>
                  会真实请求一次模型列表，不产生对话费用。
                </Text>
              )}
            </View>
          </>
        ) : (
          <>
            <TextField
              label="本地服务地址"
              value={baseUrl}
              onChangeText={(value) => {
                setBaseUrl(value);
                setTest({ status: 'idle' });
              }}
              autoCapitalize="none"
              autoCorrect={false}
              mono
              hint="Ollama 默认监听 127.0.0.1:11434。"
            />
            <View style={styles.inlineRow}>
              <Button
                label="测试本地服务"
                variant="secondary"
                size="sm"
                loading={test.status === 'testing'}
                onPress={() => void runTest()}
              />
              {test.status === 'ok' ? (
                <Text variant="micro" color={colors.success} style={styles.testText}>
                  {test.detail}
                </Text>
              ) : test.status === 'fail' ? (
                <Text variant="micro" color={colors.danger} style={styles.testText}>
                  {test.detail}
                </Text>
              ) : (
                <Text variant="micro" color={colors.muted} style={styles.testText}>
                  本地模型不需要 API Key；保存时内核会写入一个本地占位值。
                </Text>
              )}
            </View>
          </>
        )}

        <TextField
          label="默认模型"
          value={model}
          onChangeText={setModel}
          autoCapitalize="none"
          autoCorrect={false}
          mono
          placeholder={PROVIDER_PRESETS[source].model}
          hint="对话与任务默认使用这个模型，之后可以在「我的」里修改。"
        />

      </Card>

      <Card style={styles.section}>
        <Text variant="subheading">本机设置</Text>
        <TextField
          label="工作目录"
          value={workspaceDir}
          onChangeText={setWorkspaceDir}
          autoCapitalize="none"
          autoCorrect={false}
          mono
          hint="内核的数据、记忆和下载资源都放这里。修改后下次启动内核生效。"
        />
        <View style={styles.tokenRow}>
          <View style={styles.tokenText}>
            <Text variant="small" color={colors.inkSoft} style={styles.tokenLabel}>
              访问令牌
            </Text>
            <Text variant="mono" color={token ? colors.ink : colors.muted} numberOfLines={1}>
              {maskToken(token)}
            </Text>
            <Text variant="micro" color={colors.muted}>
              手机上的其他应用拿到它就能调用内核，请勿外传。
            </Text>
          </View>
          <View style={styles.tokenActions}>
            <Pressable onPress={() => void copyToken()} style={styles.iconButton}>
              <Ionicons name="copy-outline" size={17} color={colors.accent} />
            </Pressable>
            <Pressable onPress={() => void refreshToken()} style={styles.iconButton}>
              <Ionicons name="refresh" size={17} color={colors.accent} />
            </Pressable>
          </View>
        </View>
      </Card>

      <Card style={styles.section}>
        <Text variant="subheading">隐私</Text>
        <SwitchRow
          title="本地优先"
          detail="文件、记忆和索引不离开设备；云端模型只收到必要上下文。"
          value={privacy.localFirst}
          onChange={(value) => setPrivacy({ ...privacy, localFirst: value })}
        />
        <View style={styles.divider} />
        <SwitchRow
          title="匿名诊断"
          detail="发送崩溃与性能数据，不包含对话和文件内容。"
          value={privacy.diagnostics}
          onChange={(value) => setPrivacy({ ...privacy, diagnostics: value })}
        />
        <View style={styles.divider} />
        <SwitchRow
          title="自动检查资源更新"
          detail="只检查版本，不会自动下载大文件。"
          value={privacy.autoUpdate}
          onChange={(value) => setPrivacy({ ...privacy, autoUpdate: value })}
        />
      </Card>

      {saveError ? (
        <Card tone="alt" style={styles.warnCard}>
          <Text variant="small" color={colors.danger}>
            {saveError}
          </Text>
        </Card>
      ) : null}

      <View style={styles.footerBlock}>
        <Button
          label={saving ? '正在保存…' : '保存并完成'}
          onPress={() => void persistAndContinue()}
          disabled={!canSave}
          loading={saving}
          fullWidth
        />
        {keyMissing ? (
          <Text variant="micro" color={colors.muted} align="center">
            云端模型需要至少 8 位的 API Key。
          </Text>
        ) : null}
        <Button label="返回安装页" variant="ghost" onPress={onBack} fullWidth />
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  head: {
    gap: space.md,
    paddingTop: space.md,
  },
  warnCard: {
    borderStyle: 'dashed',
  },
  section: {
    gap: space.lg,
  },
  sectionHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  inlineRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    flexWrap: 'wrap',
  },
  testText: {
    flex: 1,
    minWidth: 160,
    lineHeight: 17,
  },
  advancedToggle: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    alignSelf: 'flex-start',
  },
  tokenRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
  },
  tokenText: {
    flex: 1,
    gap: 3,
  },
  tokenLabel: {
    fontWeight: '600',
  },
  tokenActions: {
    flexDirection: 'row',
    gap: space.sm,
  },
  iconButton: {
    width: 36,
    height: 36,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.surfaceAlt,
    alignItems: 'center',
    justifyContent: 'center',
  },
  divider: {
    height: StyleSheet.hairlineWidth,
    backgroundColor: colors.line,
  },
  footerBlock: {
    gap: space.sm,
    paddingTop: space.sm,
  },
});
