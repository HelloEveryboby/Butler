import { Redirect } from 'expo-router';
import { useApp } from '../state/AppProvider';

export default function Index() {
  const { onboardingComplete } = useApp();
  return <Redirect href={onboardingComplete ? '/(tabs)' : '/onboarding'} />;
}
