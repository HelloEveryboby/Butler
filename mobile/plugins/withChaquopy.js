const fs = require('fs');
const path = require('path');
const {
  withAndroidManifest,
  withAppBuildGradle,
  withDangerousMod,
  withMainApplication,
  withProjectBuildGradle,
} = require('@expo/config-plugins');
const { resolveDependencies } = require('../scripts/runtime-layout.cjs');

const CHAQUOPY_VERSION = '17.2.0';

// 依赖清单从仓库根目录的 requirements.txt 派生，和 core.zip 打包共用同一份分级策略。
const REPO_ROOT = path.resolve(__dirname, '..', '..');
const DEPENDENCIES = resolveDependencies(REPO_ROOT);
const PYTHON_PACKAGES = DEPENDENCIES.install;

function copyFile(from, to) {
  fs.mkdirSync(path.dirname(to), { recursive: true });
  fs.copyFileSync(from, to);
}

function ensureBuildPython() {
  if (process.env.CHAQUOPY_BUILD_PYTHON) return process.env.CHAQUOPY_BUILD_PYTHON;
  return process.platform === 'win32' ? 'python' : 'python3';
}

function applyAppGradle(contents) {
  let next = contents;

  if (!next.includes('com.chaquo.python')) {
    next = next.replace(
      /apply plugin: "com\.facebook\.react"/,
      (match) => `${match}\napply plugin: "com.chaquo.python"`,
    );
  }

  if (!next.includes('abiFilters "arm64-v8a"')) {
    const pythonBlock = [
      '        ndk { abiFilters "arm64-v8a", "x86_64" }',
      '        python {',
      '            version "3.11"',
      `            buildPython "${ensureBuildPython()}"`,
      '            pip {',
      ...PYTHON_PACKAGES.map((name) => `                install "${name}"`),
      '            }',
      '        }',
    ].join('\n');
    next = next.replace('defaultConfig {', `defaultConfig {\n${pythonBlock}`);
  }

  return next;
}

function applyProjectGradle(contents) {
  if (contents.includes('com.chaquo.python:gradle')) return contents;
  return contents.replace(
    /dependencies\s*\{/,
    `dependencies {\n        classpath("com.chaquo.python:gradle:${CHAQUOPY_VERSION}")`,
  );
}

module.exports = function withChaquopy(config) {
  const appPackage = config.android?.package || 'com.butler.mobile';
  const packagePath = appPackage.split('.').join('/');
  const root = path.resolve(__dirname, '..');
  const nativeRoot = path.join(root, 'native');

  console.log(
    `[chaquopy] 随包安装 ${PYTHON_PACKAGES.length} 个依赖；` +
      `待真机验证 ${DEPENDENCIES.pending.length} 个；` +
      `桌面专属 ${DEPENDENCIES.excluded.length} 个`,
  );
  for (const item of DEPENDENCIES.pending) {
    console.log(`[chaquopy] 待验证 ${item.name}：${item.reason}`);
  }

  config = withDangerousMod(config, [
    'android',
    async (modConfig) => {
      const androidRoot = modConfig.modRequest.platformProjectRoot;
      const javaRoot = path.join(
        androidRoot,
        'app',
        'src',
        'main',
        'java',
        packagePath,
      );
      copyFile(
        path.join(nativeRoot, 'kotlin', 'ButlerCoreModule.kt'),
        path.join(javaRoot, 'ButlerCoreModule.kt'),
      );
      copyFile(
        path.join(nativeRoot, 'kotlin', 'ButlerCorePackage.kt'),
        path.join(javaRoot, 'ButlerCorePackage.kt'),
      );
      copyFile(
        path.join(nativeRoot, 'python', 'butler_entry.py'),
        path.join(androidRoot, 'app', 'src', 'main', 'python', 'butler_entry.py'),
      );

      const xmlDir = path.join(androidRoot, 'app', 'src', 'main', 'res', 'xml');
      fs.mkdirSync(xmlDir, { recursive: true });
      fs.writeFileSync(
        path.join(xmlDir, 'network_security_config.xml'),
        [
          '<?xml version="1.0" encoding="utf-8"?>',
          '<network-security-config>',
          '  <base-config cleartextTrafficPermitted="false" />',
          '  <domain-config cleartextTrafficPermitted="true">',
          '    <domain includeSubdomains="false">127.0.0.1</domain>',
          '    <domain includeSubdomains="false">localhost</domain>',
          '    <domain includeSubdomains="false">10.0.2.2</domain>',
          '  </domain-config>',
          '</network-security-config>',
          '',
        ].join('\n'),
      );
      return modConfig;
    },
  ]);

  config = withAppBuildGradle(config, (modConfig) => {
    if (modConfig.modResults.language === 'groovy') {
      modConfig.modResults.contents = applyAppGradle(modConfig.modResults.contents);
    }
    return modConfig;
  });

  config = withProjectBuildGradle(config, (modConfig) => {
    if (modConfig.modResults.language === 'groovy') {
      modConfig.modResults.contents = applyProjectGradle(modConfig.modResults.contents);
    }
    return modConfig;
  });

  config = withMainApplication(config, (modConfig) => {
    if (modConfig.modResults.language !== 'kt') return modConfig;
    let contents = modConfig.modResults.contents;
    if (!contents.includes('ButlerCorePackage()')) {
      contents = contents.replace(
        'PackageList(this).packages.apply {',
        'PackageList(this).packages.apply {\n              add(ButlerCorePackage())',
      );
    }
    if (appPackage !== 'com.butler.mobile' && !contents.includes('import com.butler.mobile.ButlerCorePackage')) {
      contents = contents.replace(
        /^(package .*)$/m,
        '$1\n\nimport com.butler.mobile.ButlerCorePackage',
      );
    }
    modConfig.modResults.contents = contents;
    return modConfig;
  });

  config = withAndroidManifest(config, (modConfig) => {
    const manifest = modConfig.modResults.manifest;
    manifest.application = manifest.application || [];
    const application = manifest.application[0] || {};
    application.$ = application.$ || {};
    application.$['android:networkSecurityConfig'] = '@xml/network_security_config';
    manifest.application[0] = application;

    const permissions = new Set(
      (manifest['uses-permission'] || []).map((item) => item.$?.['android:name']),
    );
    for (const permission of [
      'android.permission.INTERNET',
      'android.permission.ACCESS_NETWORK_STATE',
      'android.permission.POST_NOTIFICATIONS',
    ]) {
      if (!permissions.has(permission)) {
        manifest['uses-permission'] = manifest['uses-permission'] || [];
        manifest['uses-permission'].push({ $: { 'android:name': permission } });
      }
    }
    modConfig.modResults.manifest = manifest;
    return modConfig;
  });

  return config;
};
