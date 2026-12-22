#!/usr/bin/env bash
# 在 zsh/bash 中通过 source scripts/env.sh 使用。

if [ -n "${ZSH_VERSION:-}" ]; then
  _butler_script="${(%):-%x}"
else
  _butler_script="${BASH_SOURCE[0]}"
fi
_butler_root="$(cd "$(dirname "$_butler_script")/.." && pwd)"
_butler_tools="$_butler_root/.tools"

export ANDROID_HOME="$_butler_tools/android-sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export GRADLE_USER_HOME="$_butler_tools/gradle-home"
if command -v mise >/dev/null 2>&1; then
  export JAVA_HOME="$(mise where java@17.0.20+101)"
fi
export PATH="$_butler_tools/node-v24.3.0/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin:${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"

unset _butler_script _butler_root _butler_tools
