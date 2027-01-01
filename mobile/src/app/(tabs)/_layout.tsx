import { Ionicons } from '@expo/vector-icons';
import { Tabs } from 'expo-router';
import { StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { colors, fonts, layout } from '../../theme/tokens';

type IconName = keyof typeof Ionicons.glyphMap;

const icons: Record<string, { active: IconName; inactive: IconName }> = {
  index: { active: 'sunny', inactive: 'sunny-outline' },
  chat: { active: 'chatbubble-ellipses', inactive: 'chatbubble-ellipses-outline' },
  skills: { active: 'grid', inactive: 'grid-outline' },
  tasks: { active: 'checkbox', inactive: 'checkbox-outline' },
  me: { active: 'person', inactive: 'person-outline' },
};

export default function TabsLayout() {
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={({ route }) => ({
        headerShown: false,
        tabBarActiveTintColor: colors.accent,
        tabBarInactiveTintColor: '#8e8e93',
        tabBarStyle: {
          backgroundColor: colors.surface,
          borderTopColor: colors.line,
          borderTopWidth: StyleSheet.hairlineWidth,
          height: layout.tabBarHeight + insets.bottom,
          paddingTop: 4,
          paddingBottom: insets.bottom,
        },
        tabBarLabelStyle: {
          fontFamily: fonts.sans,
          fontSize: 10,
          fontWeight: '500',
          letterSpacing: 0.05,
        },
        tabBarItemStyle: { paddingVertical: 2 },
        sceneStyle: { backgroundColor: colors.paper },
        tabBarIcon: ({ color, focused, size }) => {
          const pair = icons[route.name] ?? icons.index;
          return (
            <Ionicons
              name={focused ? pair.active : pair.inactive}
              size={size ?? 25}
              color={color as string}
            />
          );
        },
      })}
    >
      <Tabs.Screen name="index" options={{ title: '今日' }} />
      <Tabs.Screen name="chat" options={{ title: '对话' }} />
      <Tabs.Screen name="skills" options={{ title: '技能' }} />
      <Tabs.Screen name="tasks" options={{ title: '任务' }} />
      <Tabs.Screen name="me" options={{ title: '我的' }} />
    </Tabs>
  );
}
