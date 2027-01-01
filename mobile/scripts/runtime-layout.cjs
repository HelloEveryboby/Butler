/**
 * 手机端「整体 Butler」的打包布局与依赖策略。
 * 打包脚本（build-core-pack.mjs）与 Chaquopy 插件共用同一份定义，避免两边漂移。
 */
const fs = require('node:fs');
const path = require('node:path');

/** 整个 Butler 运行所需的仓库根目录 */
const INCLUDE_ROOTS = [
  'butler',
  'package',
  'programs',
  'skills',
  'config',
  'bin',
  'capabilities',
  'scripts',
  'assets',
];

/** 根目录下属于运行时入口/元数据的文件 */
const INCLUDE_FILES = [
  'VERSION',
  'pyproject.toml',
  'requirements.txt',
  'butler.py',
  'butler_cli.py',
  'butler_launcher.py',
];

/** 开发期或产物目录，不进入手机包 */
const SKIP_DIRS = new Set([
  '__pycache__',
  'node_modules',
  'node_modules.bak',
  '.git',
  '.github',
  '.pytest_cache',
  '.mypy_cache',
  '.venv',
  'venv',
  'env',
  'dist',
  'build',
  'target',
  'release',
  'repo',
  'tests',
  'docs',
  'verification',
  'web',
  'frontend',
  'mobile',
  'data',
  'logs',
]);

/** 编译产物/缓存，跨平台无法复用 */
const SKIP_EXT = new Set([
  '.pyc',
  '.pyo',
  '.pyd',
  '.so',
  '.dylib',
  '.dll',
  '.exe',
  '.o',
  '.obj',
  '.a',
  '.lib',
  '.class',
  '.jar',
  '.zip',
  '.log',
  '.tmp',
  '.db',
  '.sqlite',
]);

/** 无扩展名的可执行二进制（如编译好的 terminal_service） */
function isNativeBinary(buffer) {
  if (buffer.length < 4) return false;
  if (buffer[0] === 0x7f && buffer[1] === 0x45 && buffer[2] === 0x4c && buffer[3] === 0x46) {
    return true;
  }
  // Mach-O / PE
  const magic = buffer.readUInt32BE(0);
  return magic === 0xfeedface || magic === 0xfeedfacf || magic === 0x4d5a0000;
}

/**
 * 依赖分级：
 * - install：纯 Python 或 Chaquopy 已支持，随包安装
 * - pending：原生扩展，需要真机验证后再打开（默认不装，避免构建失败）
 * - excluded：桌面专属，Android 没有对应能力
 */
const DEPENDENCY_EXCLUDED = {
  pyautogui: '桌面鼠标键盘控制，Android 无对应 API',
  mss: '桌面截屏，手机用系统截图/无障碍替代',
  pyaudio: '需要系统音频设备，手机用系统录音 API',
  sounddevice: 'PortAudio 原生库，Android 不提供',
  pyttsx3: '依赖系统 TTS 引擎，手机用系统语音合成',
  pygame: 'SDL 窗口/音频栈，手机端不用',
  tkinterdnd2: 'Tk 桌面窗口',
  'opencv-python': '原生 OpenCV，体积与 ABI 都不适配手机',
  selenium: '需要桌面浏览器与驱动',
  'webdriver-manager': '配合 selenium 的桌面驱动管理',
  redis: '需要 Redis 服务端',
  redisvl: '依赖 Redis 服务端',
  zvec: '原生向量库，无 Android 轮子',
  'audioop-lts': '仅在 Python 3.13+ 需要；Chaquopy 用 3.11',
};

const DEPENDENCY_PENDING = {
  numpy: '原生 BLAS，需真机确认 Chaquopy 轮子',
  scipy: '原生 BLAS，需真机确认',
  pandas: '依赖 numpy，需真机确认',
  'scikit-learn': '依赖 numpy/scipy，需真机确认',
  Pillow: '图像编解码原生扩展，需真机确认',
  lxml: 'libxml2 原生扩展，需真机确认',
  pymupdf: 'PDF 原生库，需真机确认',
  psutil: '进程/系统信息原生扩展，需真机确认',
  reportlab: 'PDF 生成含原生组件，需真机确认',
  pycryptodome: '原生加密扩展，可改用内置 hashlib/hmac',
  twisted: '事件循环与部分原生扩展，需真机确认',
  pytesseract: '还需额外安装 tesseract 二进制',
  watchdog: '文件事件原生扩展，可降级为轮询',
};

function parseRequirementName(line) {
  const cleaned = line.split('#')[0].trim();
  if (!cleaned) return null;
  const match = cleaned.match(/^([A-Za-z0-9_.\-]+)/);
  return match ? match[1] : null;
}

function readRequirements(repoRoot) {
  const file = path.join(repoRoot, 'requirements.txt');
  if (!fs.existsSync(file)) return [];
  const seen = new Set();
  const names = [];
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const name = parseRequirementName(line);
    if (!name || seen.has(name.toLowerCase())) continue;
    seen.add(name.toLowerCase());
    names.push(name);
  }
  return names;
}

/** 返回 { install, pending, excluded } 三组依赖名 */
function resolveDependencies(repoRoot) {
  const install = [];
  const pending = [];
  const excluded = [];
  for (const name of readRequirements(repoRoot)) {
    if (DEPENDENCY_EXCLUDED[name]) {
      excluded.push({ name, reason: DEPENDENCY_EXCLUDED[name] });
    } else if (DEPENDENCY_PENDING[name]) {
      pending.push({ name, reason: DEPENDENCY_PENDING[name] });
    } else {
      install.push(name);
    }
  }
  return { install, pending, excluded };
}

module.exports = {
  INCLUDE_ROOTS,
  INCLUDE_FILES,
  SKIP_DIRS,
  SKIP_EXT,
  isNativeBinary,
  readRequirements,
  resolveDependencies,
};
