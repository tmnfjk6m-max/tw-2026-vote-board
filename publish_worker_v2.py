# -*- coding: utf-8 -*-
"""
E-068 非阻塞發布 worker（背景執行，失敗不回堵 collector）
- 讀取本機 vote_data.json 與前端資產，推送 main / data 兩分支；
- 推送失敗（rejected / 網路）計入 rejected_count，指數退避 10s → 20s → 40s → …上限 300s；
- 每次結果寫入 .e068_publish.json，由 collector 併入 __meta.publish；
- 預設 PUBLISH_ENABLED=0（只記狀態、不實際推送）；正式發布由 release 流程顯式開啟。

用法：
  PUBLISH_ENABLED=1 PUBLISH_REPO=/path/to/clone python3 publish_worker_v2.py
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, ".e068_publish.json")
CST = timezone(timedelta(hours=8))
ENABLED = os.environ.get("PUBLISH_ENABLED", "0") == "1"
REPO = os.environ.get("PUBLISH_REPO", "")
BRANCHES = ["main", "data"]
MAX_BACKOFF = 300


def load_state():
    try:
        return json.load(open(STATE_PATH, encoding="utf-8"))
    except Exception:
        return {"status": "local", "last_pushed": None, "rejected_count": 0,
                "last_error": None, "last_attempt": None, "branches": {}}


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def git(args, repo):
    p = subprocess.run(["git"] + args, cwd=repo, capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).strip()


def attempt(st):
    st["last_attempt"] = datetime.now(CST).isoformat(timespec="seconds")
    if not ENABLED or not REPO or not os.path.isdir(REPO):
        st["status"] = "local"
        st["last_error"] = "發布未啟用或 repo 未指定；本機落地階段"
        return
    results = {}
    any_fail = False
    for br in BRANCHES:
        try:
            rc, out = git(["push", "origin", br], REPO)
            results[br] = "ok" if rc == 0 else "fail"
            if rc != 0:
                any_fail = True
        except Exception as e:
            results[br] = "error"
            any_fail = True
            st["last_error"] = "%s: %s" % (type(e).__name__, e)
    st["branches"] = results
    if any_fail:
        st["rejected_count"] += 1
        st["status"] = "retry"
        st["last_error"] = st["last_error"] or "push rejected / 網路失敗，等待退避後重試"
    else:
        st["rejected_count"] = 0
        st["status"] = "published"
        st["last_pushed"] = st["last_attempt"]
        st["last_error"] = None


def main():
    st = load_state()
    attempt(st)
    save_state(st)
    backoff = min(MAX_BACKOFF, 10 * (2 ** min(st["rejected_count"], 5)))
    print("[publish] status=%s rejected=%d backoff=%ds" % (st["status"], st["rejected_count"], backoff))
    return 0


if __name__ == "__main__":
    sys.exit(main())
