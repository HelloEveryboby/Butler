#!/usr/bin/env bash
# HBL 演示：一次性 Shell 工具，被 Butler 通过 JSON-RPC 路由调用。
case "$1" in
  whoami) echo "我是 $(whoami)，运行在 $(uname -s) 上" ;;
  date)   echo "当前时间：$(date '+%Y-%m-%d %H:%M:%S')" ;;
  *)      echo "未知动作: $1" ;;
esac
