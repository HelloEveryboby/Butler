import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, StyleSheet, View } from 'react-native';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Card } from '../../components/Card';
import { CheckRow } from '../../components/CheckRow';
import { Text } from '../../components/Text';
import { applyEnvironmentFix, runEnvironmentChecks } from '../../services/environment';
import { colors, space } from '../../theme/tokens';
import type { EnvironmentCheck, FixKind } from '../../types';

const TITLES = ['可用存储', '运行内存', '网络连接', '电量与充电', '通知权限', '系统兼容'];

function pendingChecks(): EnvironmentCheck[] {
  return TITLES.map((title, index) => ({
    id: ['storage', 'memory', 'network', 'battery', 'notifications', 'system'][
      index
    ] as EnvironmentCheck['id'],
    title,
    detail: '正在读取设备状态…',
    status: 'running',
    blocking: index !== 3 && index !== 4,
  }));
}

interface Props {
  onNext: () => void;
  onBack: () => void;
}

export function EnvironmentStep({ onNext, onBack }: Props) {
  const [checks, setChecks] = useState<EnvironmentCheck[]>(pendingChecks);
  const [running, setRunning] = useState(false);
  const [fixing, setFixing] = useState<FixKind | null>(null);
  const [fixNote, setFixNote] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    void run();
    return () => {
      mounted.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const run = useCallback(async () => {
    setRunning(true);
    setChecks(pendingChecks());
    try {
      const result = await runEnvironmentChecks();
      if (mounted.current) setChecks(result);
    } catch (error) {
      if (mounted.current) {
        Alert.alert('检测失败', error instanceof Error ? error.message : '无法读取设备状态');
      }
    } finally {
      if (mounted.current) setRunning(false);
    }
  }, []);

  const fix = async (kind: FixKind) => {
    setFixing(kind);
    setFixNote(null);
    try {
      const note = await applyEnvironmentFix(kind);
      if (mounted.current) setFixNote(note);
    } catch (error) {
      if (mounted.current) {
        setFixNote(error instanceof Error ? error.message : '处理失败，请手动调整');
      }
    } finally {
      if (mounted.current) setFixing(null);
      await run();
    }
  };

  const blockingFailures = checks.filter((check) => check.status === 'fail' && check.blocking);
  const warns = checks.filter((check) => check.status === 'warn');
  const passes = checks.filter((check) => check.status === 'pass');
  const canContinue = !running && blockingFailures.length === 0;

  return (
    <>
      <View style={styles.head}>
        <Text variant="display">先看看这台手机能不能跑</Text>
        <Text variant="body" color={colors.inkSoft}>
          六项检查都在本机完成，不会上传设备信息。失败项会给出处理入口，建议项不阻止安装。
        </Text>
      </View>

      <Card tone="alt" style={styles.summary}>
        <View style={styles.summaryRow}>
          <Text variant="monoLarge" color={colors.ink}>
            {passes.length}
            <Text variant="mono" color={colors.muted}>
              /6
            </Text>
          </Text>
          <View style={styles.summaryText}>
            <Text variant="bodyStrong">
              {running
                ? '正在检测…'
                : blockingFailures.length > 0
                  ? `${blockingFailures.length} 项需要处理`
                  : warns.length > 0
                    ? `可以继续，${warns.length} 项建议优化`
                    : '全部通过'}
            </Text>
            <Text variant="micro" color={colors.muted}>
              {running ? '读取存储、内存、网络、电池与权限' : fixNote ?? '检测结果仅用于本次安装'}
            </Text>
          </View>
          <Button label="重测" variant="ghost" size="sm" onPress={() => void run()} disabled={running} />
        </View>
      </Card>

      <View style={styles.list}>
        {checks.map((check, index) => (
          <View key={check.id} style={[styles.item, index > 0 && styles.itemBorder]}>
            <CheckRow
              title={check.title}
              detail={check.detail}
              measured={check.measured}
              status={check.status}
              fixLabel={check.fix?.label}
              onFix={check.fix ? () => void fix(check.fix!.kind) : undefined}
              fixing={fixing === check.fix?.kind}
            />
          </View>
        ))}
      </View>

      <View style={styles.legend}>
        <Badge label="失败：阻断安装" tone="danger" />
        <Badge label="建议：可跳过" tone="warn" />
        <Badge label="通过" tone="success" />
      </View>

      <View style={styles.footerBlock}>
        <Button
          label={blockingFailures.length > 0 ? '处理完失败项后继续' : '继续选择资源包'}
          onPress={onNext}
          disabled={!canContinue}
          fullWidth
        />
        <Text variant="micro" color={colors.faint} align="center">
          {blockingFailures.length > 0
            ? '失败项处理完成后会自动重新检测。'
            : '部分修复操作会跳转到系统设置，返回后请点“重测”。'}
        </Text>
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  head: {
    gap: space.md,
    paddingTop: space.md,
  },
  summary: {
    gap: space.md,
  },
  summaryRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
  },
  summaryText: {
    flex: 1,
    gap: 2,
  },
  list: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 14,
    backgroundColor: colors.surface,
    paddingHorizontal: space.lg,
  },
  item: {
    paddingVertical: 2,
  },
  itemBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.line,
  },
  legend: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: space.sm,
  },
  footerBlock: {
    gap: space.md,
    paddingTop: space.sm,
  },
});
