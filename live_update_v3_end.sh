#!/bin/bash
# E-077 收攤式值班迴圈（mini 常駐）：抓票 → 落地 → 推送 data 分支；到 2026-11-29 00:30 自動收攤
BASE="$(cd "$(dirname "$0")" && pwd)"
LOCKD="$BASE/.v3.lock.d"
LOG="$BASE/evidence/live_v3_end.log"
INTERVAL=33
ENDLINE="2026-11-29 00:30:00"
COLLECTOR="$BASE/collect_votes_v2.py"
CLONE="$HOME/DoubaoWork/board-push-v3"
PLIST="$HOME/Library/LaunchAgents/com.chenhaowei.voteboard.v3.plist"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }
mkdir -p "$BASE/evidence"

push_round() {
  [ -d "$CLONE/.git" ] || return 0
  cp "$BASE/vote_data.json" "$CLONE/vote_data.json" 2>/dev/null || return 0
  ( cd "$CLONE" || exit 0
    git diff --quiet -- vote_data.json && exit 0
    git add vote_data.json
    git commit --amend --no-edit -q
    if git push --force origin data >>"$LOG" 2>&1; then
      echo "[$(date '+%F %T')] publish ok $(git rev-parse --short HEAD)" >> "$LOG"
    else
      echo "[$(date '+%F %T')] publish rejected" >> "$LOG"
      git fetch --depth 1 origin data >>"$LOG" 2>&1 && git reset --soft FETCH_HEAD -q
    fi )
}

finalize() {
  log "已達收攤時間 $ENDLINE，執行最後推送與停用"
  python3 - "$BASE/vote_data.json" <<'PY'
import json,sys,datetime
p=sys.argv[1]
d=json.load(open(p,encoding="utf-8"))
m=d.setdefault("__meta",{})
m["ended"]=True
m["ended_at"]=datetime.datetime.now().astimezone().isoformat(timespec="seconds")
m["ended_note"]="開票計算已於 2026-11-29 00:30 結束，本頁為最後一版資料；最終結果以中選會公告為準。"
json.dump(d,open(p,"w",encoding="utf-8"),ensure_ascii=False,separators=(",",":"))
print("ended written")
PY
  push_round
  rm -rf "$LOCKD"
  rm -f "$CLONE/.git/index.lock" 2>/dev/null
  if [ -f "$PLIST" ]; then
    launchctl bootout "gui/$(id -u)" "$PLIST" >>"$LOG" 2>&1 && log "已 bootout $PLIST"
  fi
  log "收攤完成，退出"
  exit 0
}

END_TS=$(date -j -f "%Y-%m-%d %H:%M:%S" "$ENDLINE" +%s 2>/dev/null)
[ -n "$END_TS" ] || { log "ENDLINE 解析失敗，退出"; exit 1; }
[ "$(date +%s)" -gt "$END_TS" ] && finalize

if ! mkdir "$LOCKD" 2>/dev/null; then
  OLD="$(cat "$LOCKD/pid" 2>/dev/null)"
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then log "已有實例 pid=$OLD，退出"; exit 0; fi
  rm -rf "$LOCKD" && mkdir "$LOCKD" || exit 1
fi
echo $$ > "$LOCKD/pid"
trap 'rm -rf "$LOCKD"' EXIT

log "start pid=$$ interval=${INTERVAL}s endline=$ENDLINE"
while :; do
  if [ "$(date +%s)" -gt "$END_TS" ]; then finalize; fi
  if python3 "$COLLECTOR" >> "$LOG" 2>&1; then log "collector ok"; else log "collector failed"; fi
  push_round
  sleep "$INTERVAL"
done
