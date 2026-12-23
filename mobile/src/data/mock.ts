import type {
  CheckResult,
  EnvironmentInfo,
  Plan,
  PlanId,
  QueueItem,
  SkillSummary,
} from '../types';

/**
 * 演示数据：全部读自这里，页面不散落硬编码。
 * 接真实后端时，把这些常量换成接口返回即可（字段一一对应）。
 */

export const APP_VERSION = '0.1.0 (skeleton)';

export const USER = {
  name: '李明',
  initial: '李',
  role: '产品负责人',
  node: 'Mac mini · 家庭网络',
  plan: '本地版',
};

export const CHECKS: CheckResult[] = [
  {
    id: 'os',
    icon: 'cpu',
    title: '操作系统与运行时',
    detail: 'iOS 18.2 · React Native 0.88 就绪',
    state: 'ok',
  },
  {
    id: 'gateway',
    icon: 'zap',
    title: '本地网关',
    detail: '127.0.0.1:8787 尚未启动',
    state: 'fix',
    action: '自动修复',
  },
  {
    id: 'disk',
    icon: 'hard-drive',
    title: '磁盘空间',
    detail: '可用 42.6 GB · 本流程需要 1.2 GB',
    state: 'ok',
  },
  {
    id: 'runtime',
    icon: 'package',
    title: '模型运行时',
    detail: '未检测到 llama.cpp · 安装时自动下载',
    state: 'warn',
  },
  {
    id: 'network',
    icon: 'wifi',
    title: '网络与镜像源',
    detail: '清华镜像 · 12 ms',
    state: 'ok',
  },
  {
    id: 'perm',
    icon: 'bell',
    title: '通知与文件权限',
    detail: '通知尚未授权 · 可稍后开启',
    state: 'warn',
  },
];

export const PLANS: Plan[] = [
  {
    id: 'lite',
    name: '轻量',
    size: '480 MB',
    sizeMB: 480,
    desc: '只装对话与记忆，依赖最少',
    items: ['Python 运行时', '本地网关', '对话模块', '记忆模块'],
  },
  {
    id: 'standard',
    name: '标准',
    size: '1.2 GB',
    sizeMB: 1200,
    desc: '含 17 个技能包与本地模型，推荐大多数人',
    items: ['Python 运行时', '本地网关', 'qwen2.5-7b 量化模型', '17 个技能包', '文档解析组件'],
    badge: '推荐',
  },
  {
    id: 'full',
    name: '完整',
    size: '2.8 GB',
    sizeMB: 2800,
    desc: '再加上开发工具链与示例知识库',
    items: ['标准版全部内容', 'C/C++ 工具链', '示例知识库 820 MB', '语音识别组件'],
  },
];

export const QUEUE: Record<PlanId, QueueItem[]> = {
  lite: [
    { id: 'py', name: 'Python 运行时', detail: '3.11.6 · arm64', size: '86 MB', sizeMB: 86 },
    { id: 'gw', name: '本地网关', detail: '127.0.0.1:8787', size: '12 MB', sizeMB: 12 },
    { id: 'chat', name: '对话与记忆模块', detail: 'core/ · 不含模型', size: '120 MB', sizeMB: 120 },
  ],
  standard: [
    { id: 'py', name: 'Python 运行时', detail: '3.11.6 · arm64', size: '86 MB', sizeMB: 86 },
    { id: 'gw', name: '本地网关', detail: '127.0.0.1:8787', size: '12 MB', sizeMB: 12 },
    {
      id: 'model',
      name: 'qwen2.5-7b-instruct · Q4_K_M',
      detail: '模型权重 · 需校验 SHA256',
      size: '640 MB',
      sizeMB: 640,
    },
    {
      id: 'skills',
      name: '17 个技能包',
      detail: 'skills/ · 记账、打卡、记忆服务…',
      size: '180 MB',
      sizeMB: 180,
    },
    { id: 'doc', name: '文档解析组件', detail: 'PDF / DOCX / Markdown', size: '98 MB', sizeMB: 98 },
  ],
  full: [
    { id: 'py', name: 'Python 运行时', detail: '3.11.6 · arm64', size: '86 MB', sizeMB: 86 },
    { id: 'gw', name: '本地网关', detail: '127.0.0.1:8787', size: '12 MB', sizeMB: 12 },
    {
      id: 'model',
      name: 'qwen2.5-7b-instruct · Q4_K_M',
      detail: '模型权重 · 需校验 SHA256',
      size: '640 MB',
      sizeMB: 640,
    },
    {
      id: 'skills',
      name: '17 个技能包',
      detail: 'skills/ · 记账、打卡、记忆服务…',
      size: '180 MB',
      sizeMB: 180,
    },
    { id: 'doc', name: '文档解析组件', detail: 'PDF / DOCX / Markdown', size: '98 MB', sizeMB: 98 },
    { id: 'tts', name: '语音识别组件', detail: 'whisper-small · 可选', size: '64 MB', sizeMB: 64 },
    { id: 'toolchain', name: 'C/C++ 工具链', detail: 'programs/ 编译依赖', size: '420 MB', sizeMB: 420 },
    { id: 'kb', name: '示例知识库', detail: 'RAG 演示语料', size: '820 MB', sizeMB: 820 },
  ],
};

export const ENVIRONMENT: EnvironmentInfo = {
  health: '6 / 6',
  lastCheck: '今天 08:40',
  storageUsed: '1.24 GB',
  storageFree: '42.6 GB',
  gateway: '127.0.0.1:8787',
  model: 'qwen2.5-7b-instruct · Q4_K_M',
  components: [
    {
      id: 'py',
      name: 'Python 运行时',
      version: '3.11.6',
      size: '86 MB',
      state: 'ok',
      note: '系统级安装',
    },
    {
      id: 'gw',
      name: '本地网关',
      version: '0.9.0',
      size: '12 MB',
      state: 'ok',
      note: '开机自启',
    },
    {
      id: 'model',
      name: 'qwen2.5-7b-instruct',
      version: 'Q4_K_M',
      size: '640 MB',
      state: 'ok',
      note: '本地推理',
    },
    {
      id: 'skills',
      name: '技能包',
      version: '17 个',
      size: '180 MB',
      state: 'ok',
      note: '3 个可更新',
    },
    {
      id: 'doc',
      name: '文档解析组件',
      version: '1.2.0',
      size: '98 MB',
      state: 'ok',
      note: 'PDF / DOCX',
    },
    {
      id: 'tts',
      name: '语音识别组件',
      version: 'whisper-small',
      size: '64 MB',
      state: 'off',
      note: '未启用',
    },
  ],
};

/** 主界面用的少量演示数据（v2 会被真实接口替换） */
export const SKILLS: SkillSummary[] = [
  {
    id: 'expense_tracker',
    name: '记账',
    icon: 'file-text',
    desc: '记收支、按类别与月份汇总',
    version: '1.4.2',
    state: 'running',
  },
  {
    id: 'habit_tracker',
    name: '习惯打卡',
    icon: 'check-square',
    desc: '每日打卡与连续天数统计',
    version: '1.2.0',
    state: 'running',
  },
  {
    id: 'ai_memory',
    name: '记忆服务',
    icon: 'cpu',
    desc: '长期记忆的检索与整理',
    version: '2.0.1',
    state: 'running',
  },
  {
    id: 'calculator',
    name: '计算器',
    icon: 'hash',
    desc: '科学计算与单位换算',
    version: '1.0.6',
    state: 'installed',
  },
  {
    id: 'password_generator',
    name: '密码生成',
    icon: 'key',
    desc: '高熵密码与口令短语',
    version: '1.0.0',
    state: 'installed',
  },
  {
    id: 'pixel_pet',
    name: '像素宠物',
    icon: 'moon',
    desc: '桌面上的像素小伙伴',
    version: '0.4.1',
    state: 'idle',
  },
];

export const TODAY_SCHEDULE = [
  { time: '09:30', title: '产品周会 · 移动端原型评审', place: '腾讯会议', tag: '工作' },
  { time: '11:00', title: '牙科复查', place: '和睦家 3F', tag: '个人' },
  { time: '14:00', title: '与测试对齐验收标准', place: '工位', tag: '工作' },
];

export const TODAY_ACTIVITY = [
  { icon: 'calendar' as const, title: '整理了今日日程', desc: '发现 2 处时间冲突', time: '08:40' },
  { icon: 'file-text' as const, title: '完成昨日消费汇总', desc: '3 笔支出，合计 ¥186.50', time: '08:12' },
];
