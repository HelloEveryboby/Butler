import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { DefaultTheme, NavigationContainer, type Theme } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import React from 'react';

import { ChatScreen } from '../app/ChatScreen';
import { EnvScreen } from '../app/EnvScreen';
import { MeScreen } from '../app/MeScreen';
import { SkillsScreen } from '../app/SkillsScreen';
import { TasksScreen } from '../app/TasksScreen';
import { TodayScreen } from '../app/TodayScreen';
import { Icon } from '../components/Icon';
import { ConfigScreen } from '../setup/ConfigScreen';
import { DoneScreen } from '../setup/DoneScreen';
import { EnvCheckScreen } from '../setup/EnvCheckScreen';
import { InstallScreen } from '../setup/InstallScreen';
import { PlanScreen } from '../setup/PlanScreen';
import { WelcomeScreen } from '../setup/WelcomeScreen';
import { useSetup } from '../state/SetupContext';
import { colors, font } from '../theme/tokens';
import type { MainStackParamList, SetupStackParamList, TabParamList } from './types';

const SetupStack = createNativeStackNavigator<SetupStackParamList>();
const MainStack = createNativeStackNavigator<MainStackParamList>();
const Tab = createBottomTabNavigator<TabParamList>();

const navTheme: Theme = {
  ...DefaultTheme,
  colors: {
    ...DefaultTheme.colors,
    primary: colors.accent,
    background: colors.paper,
    card: colors.paper2,
    text: colors.ink,
    border: colors.line,
    notification: colors.bad,
  },
};

const screenOptions = {
  headerShown: false,
  contentStyle: { backgroundColor: colors.paper },
} as const;

function SetupNavigator(): React.JSX.Element {
  return (
    <SetupStack.Navigator screenOptions={screenOptions} initialRouteName="Welcome">
      <SetupStack.Screen name="Welcome" component={WelcomeScreen} />
      <SetupStack.Screen name="EnvCheck" component={EnvCheckScreen} />
      <SetupStack.Screen name="Plan" component={PlanScreen} />
      <SetupStack.Screen name="Install" component={InstallScreen} />
      <SetupStack.Screen name="Config" component={ConfigScreen} />
      <SetupStack.Screen name="Done" component={DoneScreen} />
    </SetupStack.Navigator>
  );
}

function Tabs(): React.JSX.Element {
  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colors.accent,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: {
          backgroundColor: colors.paper2,
          borderTopColor: colors.line,
        },
        tabBarLabelStyle: { fontSize: 10, fontFamily: font.body },
      }}
    >
      <Tab.Screen
        name="Today"
        component={TodayScreen}
        options={{
          title: '今日',
          tabBarIcon: ({ color }) => <Icon name="home" size={21} color={color} />,
        }}
      />
      <Tab.Screen
        name="Chat"
        component={ChatScreen}
        options={{
          title: '对话',
          tabBarIcon: ({ color }) => <Icon name="message-circle" size={21} color={color} />,
        }}
      />
      <Tab.Screen
        name="Skills"
        component={SkillsScreen}
        options={{
          title: '技能',
          tabBarIcon: ({ color }) => <Icon name="grid" size={21} color={color} />,
        }}
      />
      <Tab.Screen
        name="Tasks"
        component={TasksScreen}
        options={{
          title: '任务',
          tabBarIcon: ({ color }) => <Icon name="check-square" size={21} color={color} />,
        }}
      />
      <Tab.Screen
        name="Me"
        component={MeScreen}
        options={{
          title: '我的',
          tabBarIcon: ({ color }) => <Icon name="user" size={21} color={color} />,
        }}
      />
    </Tab.Navigator>
  );
}

function MainNavigator(): React.JSX.Element {
  return (
    <MainStack.Navigator screenOptions={screenOptions}>
      <MainStack.Screen name="Tabs" component={Tabs} />
      <MainStack.Screen name="Env" component={EnvScreen} />
    </MainStack.Navigator>
  );
}

export function RootNavigator(): React.JSX.Element {
  const { completed } = useSetup();
  return (
    <NavigationContainer theme={navTheme}>
      {completed ? <MainNavigator /> : <SetupNavigator />}
    </NavigationContainer>
  );
}
