import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { readJson, writeJson, KEYS } from '../../lib/storage';
import { defaultPackBaseUrl, PACKS } from '../../lib/packs';
import { useApp } from '../../state/AppProvider';
import type { PackId } from '../../types';
import { OnboardingShell } from './OnboardingShell';
import { WelcomeStep } from './WelcomeStep';
import { EnvironmentStep } from './EnvironmentStep';
import { ResourcePackStep } from './ResourcePackStep';
import { InstallStep } from './InstallStep';
import { ConfigStep } from './ConfigStep';
import { DoneStep } from './DoneStep';

export function OnboardingFlow() {
  const router = useRouter();
  const {
    step,
    setStep,
    install,
    config,
    token,
    service,
    saveInstall,
    saveConfig,
    setService,
    setToken,
    completeOnboarding,
  } = useApp();

  const [packId, setPackId] = useState<PackId>('standard');
  const [manifestBaseUrl, setManifestBaseUrl] = useState(defaultPackBaseUrl());
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    void (async () => {
      const [savedPack, savedBase] = await Promise.all([
        readJson<PackId>(KEYS.packSelected, 'standard'),
        readJson<string>(KEYS.packBaseUrl, defaultPackBaseUrl()),
      ]);
      if (PACKS.some((pack) => pack.id === savedPack)) setPackId(savedPack);
      setManifestBaseUrl(savedBase || defaultPackBaseUrl());
      setRestored(true);
    })();
  }, []);

  useEffect(() => {
    if (!restored || !install) return;
    const inProgress = ['preparing', 'downloading', 'paused', 'verifying', 'extracting', 'starting', 'failed', 'done'].includes(
      install.phase,
    );
    if (inProgress && step < 3) {
      setStep(3);
    }
    if (install.phase === 'done' && step === 3 && config.configuredAt) {
      setStep(5);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [restored, install?.phase]);

  const selectPack = (id: PackId) => {
    setPackId(id);
    void writeJson(KEYS.packSelected, id);
  };

  const changeBaseUrl = (value: string) => {
    setManifestBaseUrl(value);
    void writeJson(KEYS.packBaseUrl, value);
  };

  const enterApp = () => {
    completeOnboarding();
    router.replace('/(tabs)');
  };

  const cancelInstall = () => {
    saveInstall(null);
    setStep(2);
  };

  const back = step > 0 && step !== 3 && step !== 5 ? () => setStep(step - 1) : undefined;

  return (
    <OnboardingShell step={step} onBack={back}>
      {step === 0 ? <WelcomeStep onNext={() => setStep(1)} /> : null}
      {step === 1 ? (
        <EnvironmentStep onNext={() => setStep(2)} onBack={() => setStep(0)} />
      ) : null}
      {step === 2 ? (
        <ResourcePackStep
          selected={packId}
          onSelect={selectPack}
          baseUrl={manifestBaseUrl}
          onChangeBaseUrl={changeBaseUrl}
          onNext={() => setStep(3)}
          onBack={() => setStep(1)}
        />
      ) : null}
      {step === 3 ? (
        <InstallStep
          packId={packId}
          manifestBaseUrl={manifestBaseUrl}
          config={config}
          token={token}
          initial={install}
          onSnapshot={saveInstall}
          onService={setService}
          onToken={setToken}
          onNext={() => setStep(4)}
          onCancel={cancelInstall}
        />
      ) : null}
      {step === 4 ? (
        <ConfigStep
          config={config}
          token={token}
          service={service}
          onSave={saveConfig}
          onToken={setToken}
          onNext={() => setStep(5)}
          onBack={() => setStep(3)}
        />
      ) : null}
      {step === 5 ? (
        <DoneStep
          install={install}
          config={config}
          token={token}
          service={service}
          onEnter={enterApp}
        />
      ) : null}
    </OnboardingShell>
  );
}
