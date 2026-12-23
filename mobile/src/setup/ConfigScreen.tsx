import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import * as Clipboard from 'expo-clipboard';
import React, { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { AppBar, Field, PageHeading, Screen, StepBar, SwitchRow } from '../components/layout';
import { Button, Card, Chip, Placeholder } from '../components/ui';
import { finishSetup, validateModelKey } from '../services/setupApi';
import { useSetup } from '../state/SetupContext';
import { colors, font, space } from '../theme/tokens';
import type { Provider } from '../types';
import type { SetupStackParamList } from '../navigation/types';

type Props = NativeStackScreenProps<SetupStackParamList, 'Config'>;

const PROVIDERS: { id: Provider; label: string }[] = [
  { id: 'local', label: '本地模型' },
  { id: 'deepseek', label: 'DeepSeek' },
  { id: 'openai', label: 'OpenAI' },
];

const MODELS: Record<Provider, string[]> = {
  local: ['qwen2.5-7b-instruct', 'qwen3-4b-instruct'],
  deepseek: ['deepseek-v4', 'deepseek-chat'],
  openai: ['gpt-4o-mini', 'gpt-4.1-mini'],
};

type KeyStatus = 'idle' | 'checking' | 'ok' | 'bad';

export function ConfigScreen({ navigation }: Props): React.JSX.Element {
  const { config, updateConfig } = useSetup();
  const [provider, setProvider] = useState<Provider>(config.provider);
  const [model, setModel] = useState<string>(MODELS[config.provider][0] ?? '');
  const [apiKey, setApiKey] = useState('');
  const [keyStatus, setKeyStatus] = useState<KeyStatus>('idle');
  const [keyMessage, setKeyMessage] = useState('');
  const [workDir, setWorkDir] = useState(config.workDir);
  const [blockExternal, setBlockExternal] = useState(config.blockExternal);
  const [localOnly, setLocalOnly] = useState(config.localOnly);
  const [copied, setCopied] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [touched, setTouched] = useState(false);

  const needKey = provider !== 'local';

  const pickProvider = (next: Provider): void => {
    setProvider(next);
    setModel(MODELS[next][0] ?? '');
    setKeyStatus('idle');
    setKeyMessage('');
    setTouched(false);
  };

  const testKey = async (): Promise<boolean> => {
    setKeyStatus('checking');
    const result = await validateModelKey(provider, apiKey);
    setKeyStatus(result.ok ? 'ok' : 'bad');
    setKeyMessage(result.message);
    return result.ok;
  };

  const copyToken = async (): Promise<void> => {
    await Clipboard.setStringAsync(config.token);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  const submit = async (): Promise<void> => {
    setTouched(true);
    if (needKey && keyStatus !== 'ok') {
      await testKey();
      return;
    }
    setSubmitting(true);
    await finishSetup({
      provider,
      model,
      workDir,
      token: config.token,
      blockExternal,
      localOnly,
    });
    updateConfig({ provider, model, workDir, blockExternal, localOnly });
    setSubmitting(false);
    navigation.replace('Done');
  };

  const keyError = needKey && touched && keyStatus !== 'ok' ? '先测试密钥再继续' : undefined;

  return (
    <Screen
      header={
        <>
          <AppBar tag="安装" />
          <StepBar step={5} onBack={() => navigation.goBack()} />
        </>
      }
      footer={
        <>
          <Button
            label="完成初始化"
            onPress={() => void submit()}
            loading={submitting}
          />
          <Text style={styles.note}>其余偏好随时可以在「我的 · 设置」里改</Text>
        </>
      }
    >
      <PageHeading
        eyebrow="第 5 步 · 必要配置"
        title="只剩这几项"
        sub="只有影响启动的配置需要现在填，其他都能之后补。"
      />

      <Text style={styles.sectionTitle}>模型来源</Text>
      <Card style={styles.cardGap}>
        <View style={styles.chips}>
          {PROVIDERS.map((item) => (
            <Chip
              key={item.id}
              label={item.label}
              active={provider === item.id}
              onPress={() => pickProvider(item.id)}
            />
          ))}
        </View>

        {needKey ? (
          <Field
            label="API Key"
            value={apiKey}
            onChangeText={(text) => {
              setApiKey(text);
              setKeyStatus('idle');
            }}
            placeholder="sk-..."
            secure
            error={keyError}
            hint={
              keyStatus === 'ok'
                ? keyMessage
                : keyStatus === 'bad'
                  ? undefined
                  : '只保存在本机，不会上传'
            }
            right={
              <Pressable onPress={() => void testKey()} style={styles.testBtn}>
                {keyStatus === 'checking' ? (
                  <ActivityIndicator size="small" color={colors.accent} />
                ) : (
                  <Text style={styles.testText}>测试</Text>
                )}
              </Pressable>
            }
          />
        ) : (
          <Text style={styles.localHint}>本地模型已在第 4 步装好，无需密钥。</Text>
        )}

        {keyStatus === 'bad' && keyMessage ? (
          <Text style={styles.keyBad}>{keyMessage}</Text>
        ) : null}
        {keyStatus === 'ok' && keyMessage ? (
          <Text style={styles.keyOk}>{keyMessage}</Text>
        ) : null}

        <Text style={styles.label}>默认模型</Text>
        <View style={styles.chips}>
          {MODELS[provider].map((item) => (
            <Chip key={item} label={item} active={model === item} onPress={() => setModel(item)} />
          ))}
        </View>
      </Card>

      <Text style={styles.sectionTitle}>存储</Text>
      <Card>
        <Field
          label="工作目录"
          value={workDir}
          onChangeText={setWorkDir}
          placeholder="~/Butler/data"
          hint="记忆、账本、技能数据都会写在这里；建议保留在本地。"
        />
        <Text style={styles.label}>访问令牌</Text>
        <View style={styles.tokenRow}>
          <View style={styles.tokenBox}>
            <Text style={styles.tokenText} numberOfLines={1}>
              {config.token}
            </Text>
          </View>
          <Pressable onPress={() => void copyToken()} style={styles.copyBtn}>
            <Text style={styles.copyText}>{copied ? '已复制' : '复制'}</Text>
          </Pressable>
        </View>
        <Text style={styles.hint}>自动生成，用于本机 CLI 与网关通信；换设备时重新生成。</Text>
      </Card>

      <Text style={styles.sectionTitle}>隐私</Text>
      <Card>
        <SwitchRow
          title="外部动作需确认"
          sub="发送邮件、调用第三方接口前先问你"
          value={blockExternal}
          onValueChange={setBlockExternal}
        />
        <SwitchRow
          title="数据只存本地"
          sub="记忆与账本不上云（推荐）"
          value={localOnly}
          onValueChange={setLocalOnly}
        />
      </Card>

      <Text style={styles.sectionTitle}>下一版</Text>
      <Placeholder title="从备份导入配置">
        v2 支持从上一台设备或备份文件恢复模型、令牌与工作目录，省掉重复填写。
      </Placeholder>
    </Screen>
  );
}

const styles = StyleSheet.create({
  note: { textAlign: 'center', fontFamily: font.body, fontSize: 10.5, color: colors.muted },
  sectionTitle: {
    fontFamily: font.serif,
    fontSize: 15.5,
    fontWeight: '600',
    color: colors.ink,
    marginTop: space(6),
    marginBottom: space(3),
  },
  cardGap: { gap: 12 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  label: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, marginBottom: 6, marginTop: 2 },
  localHint: { fontFamily: font.body, fontSize: 11.5, color: colors.muted, lineHeight: 18 },
  testBtn: {
    height: 28,
    minWidth: 44,
    paddingHorizontal: 9,
    borderRadius: 8,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  testText: { fontFamily: font.body, fontSize: 11.5, color: colors.accent },
  keyBad: { fontFamily: font.body, fontSize: 10.5, color: colors.bad, marginTop: -4 },
  keyOk: { fontFamily: font.body, fontSize: 10.5, color: colors.ok, marginTop: -4 },
  tokenRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tokenBox: {
    flex: 1,
    height: 42,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.line,
    backgroundColor: colors.paper,
    paddingHorizontal: 12,
    justifyContent: 'center',
  },
  tokenText: { fontFamily: font.mono, fontSize: 12.5, color: colors.inkSoft },
  copyBtn: {
    height: 42,
    paddingHorizontal: 14,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.lineStrong,
    backgroundColor: colors.paper2,
    alignItems: 'center',
    justifyContent: 'center',
  },
  copyText: { fontFamily: font.body, fontSize: 12.5, color: colors.ink },
  hint: { fontFamily: font.body, fontSize: 10.5, color: colors.muted, marginTop: 6, lineHeight: 16 },
});
