# Butler Mobile（React Native + TypeScript 工程骨架）

Butler 手机客户端的 v0.1 骨架。这一版只做两件事：

1. **安装与配置链路做成真页面**：环境检测 → 资源包选择 → 下载安装 → 必要配置 → 完成，全部可点、可回退、有真实状态流转（数据为本地模拟）。
2. **主界面只留占位**：今日 / 对话 / 技能 / 任务 / 我的 + 环境与资源，结构、导航、设计令牌就位，功能点用 `Placeholder` 明确标注，等后续版本填充。

设计参照是同仓库的 HTML 高保真原型 [`../prototypes/butler-mobile`](../prototypes/butler-mobile/index.html)（390×844），配色、字号、间距一一对应。

## 技术栈

| 项 | 选择 |
| --- | --- |
| 运行时 | Expo SDK 58 · React Native 0.88 · React 19 |
| 语言 | TypeScript（`strict: true`） |
| 导航 | React Navigation 7（native-stack + bottom-tabs） |
| 图标 | `@expo/vector-icons` 的 Feather（描边风格，与原型里的 Lucide 同一视觉语言） |
| 其他 | `react-native-safe-area-context`、`expo-linear-gradient`、`expo-clipboard` |

## 本地跑起来

需要 Node.js 20+ 与 npm 10+。

```bash
cd mobile
npm install
npm start          # 等价于 npx expo start
```

启动后：

- **真机**：手机装 Expo Go，扫终端里的二维码（同一 Wi-Fi；跨网络用 `npx expo start --tunnel`）。
- **iOS 模拟器**（需 macOS + Xcode）：终端按 `i`。
- **Android 模拟器**（需 Android Studio / AVD）：终端按 `a`。
- **类型检查**：`npm run typecheck`。

> 没有原生目录（`ios/`、`android/`），走 Expo 托管工作流即可；要出原生工程时执行 `npx expo prebuild`。

## 目录结构

```
mobile/
├── App.tsx                    # SafeAreaProvider + SetupProvider + RootNavigator
├── index.ts                   # registerRootComponent 入口
├── src/
│   ├── theme/                 # 设计令牌（颜色/字号/间距/阴影）与图标类型
│   ├── components/            # 壳层与通用组件：Screen / AppBar / StepBar / Card / Row / Badge / Placeholder…
│   ├── setup/                 # 初始化主线 6 个页面 + 安装队列 hook
│   ├── app/                   # 主界面占位页：今日 / 对话 / 技能 / 任务 / 我的 / 环境与资源
│   ├── navigation/            # 路由类型 + RootNavigator（按 setup 是否完成切换根导航）
│   ├── state/                 # SetupContext：资源包、配置、完成状态
│   ├── services/setupApi.ts   # 唯一“后端”入口，全部是带 TODO 的 mock
│   └── data/mock.ts           # 唯一演示数据源
└── assets/                    # App 图标等静态资源
```

## 页面与流程

初始化（没有底部导航，线性向导）：

| 步骤 | 文件 | 做什么 |
| --- | --- | --- |
| 1 | `setup/WelcomeScreen.tsx` | 说明会安装什么、要多少空间，开始检测 |
| 2 | `setup/EnvCheckScreen.tsx` | 逐项检测；「本地网关」可一键自动修复，修复后才放行 |
| 3 | `setup/PlanScreen.tsx` | 轻量 / 标准 / 完整三档资源包，显示体积与组件 |
| 4 | `setup/InstallScreen.tsx` | 按组件顺序下载安装，可暂停/继续/取消，有总进度、单项进度与日志 |
| 5 | `setup/ConfigScreen.tsx` | 模型来源与密钥（可测试连通性）、默认模型、工作目录、访问令牌复制、隐私开关 |
| 6 | `setup/DoneScreen.tsx` | 安装摘要 + 接下来的入口，点「进入 Butler」切到主界面 |

主界面（底部 5 tab，`Env` 为栈内二级页）：

| 页面 | 文件 | 现状 |
| --- | --- | --- |
| 今日 | `app/TodayScreen.tsx` | 环境状态卡、快捷入口、日程与活动示例 + 占位标注 |
| 对话 | `app/ChatScreen.tsx` | 静态消息示例 + 禁用输入区，标注待接接口 |
| 技能 | `app/SkillsScreen.tsx` | 本地搜索 + 技能列表（6 条示例） |
| 任务 | `app/TasksScreen.tsx` | 分段控件 + 日程示例 |
| 我的 | `app/MeScreen.tsx` | 账户、统计、资产入口 |
| 环境与资源 | `app/EnvScreen.tsx` | 健康度、存储占用、组件清单、重新体检 |

状态切换在 `navigation/RootNavigator.tsx`：`SetupContext.completed` 为 `true` 时根导航直接换成主界面，所以没有“返回安装流程”的脏路由。

## 接口与数据

- 所有假数据集中在 `src/data/mock.ts`。
- 所有“后端调用”集中在 `src/services/setupApi.ts`，函数签名即目标契约，并用 `// TODO` 标注真实实现方式；接后端时只改这一个文件。
- 已预留的函数：`runEnvChecks` / `fixCheck` / `getPlans` / `getQueue` / `installComponent` / `validateModelKey` / `finishSetup` / `getEnvironment` / `recheckEnvironment`。
- `installComponent` 目前用定时器按体积模拟进度，真实实现替换为 SSE / WebSocket 进度流即可，参数形状不用改。

## 设计令牌

`src/theme/tokens.ts` 与 HTML 原型同源：

- 纸白 `#faf8f4` / 卡片 `#fffdf9` / 墨色 `#1d1c1a` / 深绿强调 `#2f5d50`
- 衬线大标题（iOS Songti SC / Android serif）+ 系统无衬线正文 + 等宽数字
- 圆角 10 / 14 / 18，间距 4 的倍数

新页面请只用这些令牌和 `src/components` 里的组件，不要再写一次性样式。

## 已知限制（v0.1）

- 初始化状态只在内存里：**杀掉 App 会重新走一遍安装演示**（接 AsyncStorage / MMKV 是明确的下一步）。
- 下载、密钥校验、配置写入都是模拟，不会真的访问网络或写文件。
- 主界面除「环境与资源」外均为占位页，交互只到导航层级。
- 未做暗色模式与平板适配。
