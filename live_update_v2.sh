#!/bin/bash
# E-068 collector v2 迴圈：60 秒一輪、單實例、caffeinate 包住、日誌寫檔
# 用法：caffeinate -i ./live_update_v2.sh
#   或：nohup caffeinate -i ./live_update_v2.sh >> evidence/live_update_v2.log 2>&1 &
# 說明：
#   - 單實例鎖（mkdir 原子操作，macOS 無 flock 命令）；第二支實例啟動即退出。
#   - 輪距為「上一輪收尾後再等 60 秒」，不與牆鐘重疊；單輪硬截止 40 秒（collector 內建）。
#   - 推送／發布不在本腳本內；資料落地本機後由發布流程另行處理。
BASE="$(cd "$(dirname "$0")" && pwd)"
LOCKD="$BASE/.e068_live_v2.lock.d"
INTERVAL=60
LOG="$BASE/evidence/live_update_v2.log"
COLLECTOR="$BASE/collect_votes_v2.py"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }

if ! mkdir "$LOCKD" 2>/dev/null; then
  OLD="$(cat "$LOCKD/pid" 2>/dev/null)"
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then
    log "已有實例 pid=$OLD，退出。"
    exit 0
  fi
  rm -rf "$LOCKD" && mkdir "$LOCKD" || exit 1
fi
echo $$ > "$LOCKD/pid"
trap 'rm -rf "$LOCKD"' EXIT

log "start pid=$$ interval=${INTERVAL}s"
while :; do
  if python3 "$COLLECTOR" >> "$LOG" 2>&1; then
    log "collector round ok"
  else
    log "collector round failed（保留上一版資料，降級由 collector 內部處理）"
  fi
  sleep "$INTERVAL"
done
