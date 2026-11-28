#!/bin/bash
# 開票期間即時抓票→推送 v2（E-059）
# 流程：每 60 秒抓一次 → 資料（縣市票數）有變才把 vote_data.json 推到 `data` 分支。
# 為什麼推 data 分支：GitHub Pages 有「10 builds/小時」軟限，若每分鐘推 main 會把 Pages 建置打爆；
# 推到 data 分支則不觸發 Pages 建置，前端改讀 raw.githubusercontent.com/<repo>/data/vote_data.json（立即生效）。
# 用法：nohup caffeinate -i ./live_poll.sh > /tmp/live_poll.log 2>&1 &
BASE="$(cd "$(dirname "$0")" && pwd)"     # 主工作區（main）
DATA="${DATA_WT:-$HOME/DoubaoWork/board-data}"   # 資料分支工作區（家目錄，重開機不失效）
INTERVAL=60
ENDLINE="2026-11-29 02:00"
LOCK="/tmp/voteboard-poll.lock"
GITLOCK="/tmp/voteboard-git.lock"
log(){ echo "[$(date '+%F %T')] $*"; }

if ! mkdir "$LOCK" 2>/dev/null; then
  OLD=$(cat "$LOCK/pid" 2>/dev/null)
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then log "已有實例 pid=$OLD，退出"; exit 0; fi
  rm -rf "$LOCK"; mkdir "$LOCK" || exit 1
fi
echo $$ > "$LOCK/pid"; trap 'rm -rf "$LOCK"' EXIT

END=$(date -j -f "%Y-%m-%d %H:%M" "$ENDLINE" +%s 2>/dev/null)
LAST=""
log "start pid=$$ interval=${INTERVAL}s data_wt=$DATA"
while :; do
  NOW=$(date +%s)
  if [ -n "$END" ] && [ "$NOW" -gt "$END" ]; then log "已過收攤時間，結束"; break; fi

  if python3 "$BASE/collect_votes.py" >> /tmp/collect.log 2>&1; then
    H=$(python3 "$BASE/hash_data.py" "$BASE/vote_data.json")
    if [ "$H" != "$LAST" ]; then
      if mkdir "$GITLOCK" 2>/dev/null; then
        OK=1
        # 先與遠端對齊，避免分叉導致 push 被拒
        ( cd "$DATA" && git fetch -q origin data && git reset -q --hard origin/data ) || OK=0
        cp "$BASE/vote_data.json" "$DATA/vote_data.json" || OK=0
        if [ "$OK" = 1 ] && ( cd "$DATA" \
             && git add vote_data.json \
             && git -c user.name=board-bot -c user.email=bot@local commit -q -m "live $(date '+%m-%d %H:%M:%S')" \
             && git push -q origin HEAD:data ); then
          log "pushed $H $(python3 -c "import json;print(json.load(open('$BASE/vote_data.json'))['__meta'].get('updated_at'))")"
          LAST="$H"
        else
          log "push 失敗（下一輪重試）"
        fi
        rm -rf "$GITLOCK"
      else
        log "git 鎖占用，跳過"
      fi
    fi
  else
    log "collect 失敗（保留舊資料）"
  fi
  sleep "$INTERVAL"
done
