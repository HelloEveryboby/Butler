import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { StyleSheet, View } from 'react-native';
import { Text } from '../components/Text';
import { AppProvider, useApp } from '../state/AppProvider';
import { colors, radius } from '../theme/tokens';

void SplashScreen.preventAutoHideAsync();

export default function RootLayout() {
  return (
    <AppProvider>
      <RootNavigator />
    </AppProvider>
  );
}

function RootNavigator() {
  const { ready } = useApp();
  const [fontsLoaded, fontError] = useFonts({
    ButlerSerif: require('../../assets/fonts/ButlerSerif-SemiBold.ttf'),
  });
  const fontsReady = fontsLoaded || Boolean(fontError);

  useEffect(() => {
    if (ready && fontsReady) void SplashScreen.hideAsync();
  }, [ready, fontsReady]);

  if (!ready || !fontsReady) {
    return (
      <View style={styles.loading}>
        <View style={styles.seal}>
          <Text variant="title" color={colors.accent} style={styles.letter}>
            B
          </Text>
        </View>
        <Text variant="small" color={colors.muted}>
          正在读取本机状态…
        </Text>
      </View>
    );
  }

  return (
    <>
      <StatusBar style="dark" />
      <Stack
        screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: colors.paper },
          animation: 'fade',
        }}
      >
        <Stack.Screen name="index" />
        <Stack.Screen name="onboarding/index" />
        <Stack.Screen name="(tabs)" />
        <Stack.Screen name="environment" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="settings/llm" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="runtimes" options={{ animation: 'slide_from_right' }} />
      </Stack>
    </>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    backgroundColor: colors.paper,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 14,
  },
  seal: {
    width: 64,
    height: 64,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.accentLine,
    backgroundColor: colors.accentSoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  letter: {
    fontSize: 30,
    lineHeight: 34,
  },
});
