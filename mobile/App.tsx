import { StatusBar } from 'expo-status-bar';
import React from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { RootNavigator } from './src/navigation/RootNavigator';
import { SetupProvider } from './src/state/SetupContext';

export default function App(): React.JSX.Element {
  return (
    <SafeAreaProvider>
      <SetupProvider>
        <StatusBar style="dark" />
        <RootNavigator />
      </SetupProvider>
    </SafeAreaProvider>
  );
}
