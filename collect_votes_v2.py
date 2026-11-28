# -*- coding: utf-8 -*-
"""
E-068 collector v2｜開票看板資料補齊與鮮度修正
- 三段獨立抓取：mayor（CEC TC 縣市長）／council（TVBS 議員 JSON，備援 pending）／referendum（CEC 2026-ref F1 公投）
- 單請求硬逾時 8s、單段 25s、整輪 40s；任一段卡住不拖垮整輪
- 寫檔 temp + os.replace 原子替換；fcntl 單實例鎖
- 每輪必寫 generated 與 __meta.heartbeat；連敗退避（1–2 次 60s，≥3 次 30 分鐘 degraded）
- 防造假：無來源的票數一律 null，不寫 0、不推算；每筆數字可回溯 __meta.sources

用法：
  python3 collect_votes_v2.py            # 正式抓取
  E068_OFFLINE=1 python3 collect_votes_v2.py   # 離線模式（讀本機快取片段，不打上游）
"""
import json
import os
import re
import ssl
import sys
import time
import fcntl
import threading
import difflib
import unicodedata
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE, "vote_data.json")
ROSTER_PATH = os.path.join(BASE, "council_roster.json")
STATE_PATH = os.path.join(BASE, ".e068_state.json")
LOCK_PATH = os.path.join(BASE, ".e068.lock")
DEFAULT_CACHE = os.path.normpath(os.path.join(BASE, "..", "evidence", "curl_samples"))
CACHE_DIR = os.environ.get("E068_CACHE_DIR", DEFAULT_CACHE)

CST = timezone(timedelta(hours=8))
SSL_CTX = ssl.create_default_context()
SSL_CTX_UNVERIFIED = ssl._create_unverified_context()

# ── 逾時與節制門檻 ──────────────────────────────────────────────
HTTP_TIMEOUT = 8.0        # 單一請求硬逾時（秒）
HTTP_RETRIES = 1          # 重試次數（不含首次）
SEG_DEADLINE = 40.0       # 單一段硬截止（秒）｜E-078：22×1.2=25.2s，25.0 會切段丟票
ROUND_DEADLINE = 40.0     # 整輪硬截止（秒）
REQ_GAP = 1.2             # 同站請求間隔（秒）｜E-078：禮節下限，不可再退
BACKOFF_SHORT = 60        # 連敗 2 次退避（秒）
BACKOFF_LONG = 1800       # 連敗 ≥3 次退避（秒，30 分鐘級）

CEC_BASE = "https://vote.cec.gov.tw"
CEC_REF_BASE = CEC_BASE + "/2026-ref"
CEC_LOCAL_BASE = CEC_BASE + "/2026-local"
CEC_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
CEC_REFERER = CEC_LOCAL_BASE + "/zh-TW/indexP.html"
REF_REFERER = CEC_REF_BASE + "/zh-TW/indexP.html"

# 22 縣市代號（沿用 E-063 口徑，保留 leading zero）
CODES = {
    "63000": "臺北市", "65000": "新北市", "68000": "桃園市", "66000": "臺中市",
    "67000": "臺南市", "64000": "高雄市", "10017": "基隆市", "10018": "新竹市",
    "10004": "新竹縣", "10005": "苗栗縣", "10007": "彰化縣", "10008": "南投縣",
    "10009": "雲林縣", "10020": "嘉義市", "10010": "嘉義縣", "10013": "屏東縣",
    "10002": "宜蘭縣", "10015": "花蓮縣", "10014": "臺東縣", "10016": "澎湖縣",
    "09020": "金門縣", "09007": "連江縣",
}
CEC_TC_PATTERN = CEC_LOCAL_BASE + "/zh-TW/TC/{serial}.html"
CEC_REF_NATIONAL = CEC_REF_BASE + "/zh-TW/F1/00000000000000000.html"
CEC_REF_QUESTION = CEC_REF_BASE + "/zh-TW/F1/question.html"
TVBS_COUNCIL_URL = "https://news.tvbs.com.tw/events/2026election/json/2026/councilor.json"
ET_ALDERMAN_PATTERN = ("https://www.ettoday.net/events/election2026/cec_data/json/"
                       "html_alderman_{code}_A03.html")
PTS_COUNCIL_PATTERN = "https://news.pts.org.tw/projects/2026-election/api/public/election/2026/councils-v2/{code}"
ET_REFERER = "https://www.ettoday.net/events/election2026/"
COUNCIL_CACHE_PATH = os.path.join(BASE, ".e068_council_cache.json")
COUNCIL_CACHE_TTL = 300  # TVBS 695KB/次，5 分鐘內重用快取
PUBLISH_STATE_PATH = os.path.join(BASE, ".e068_publish.json")

OFFLINE = os.environ.get("E068_OFFLINE", "") == "1"
# 離線快取對照（tag → 快取檔名）
CACHE_MAP = {
    TVBS_COUNCIL_URL: "TBS_council.body",
    CEC_REF_NATIONAL: "REF_F1_national.body",
    CEC_REF_QUESTION: "REF_question.body",
}


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def now_str():
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")


# ── 單實例鎖（fcntl，NONBLOCK）──────────────────────────────────
def acquire_lock():
    fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.write(str(os.getpid()))
        fh.flush()
        return fh
    except OSError:
        fh.close()
        return None


# ── HTTP（含離線快取、SSL 退路、節制間隔）────────────────────────
_last_req = {}
_gap_lock = threading.Lock()


def http_get(url, referer=CEC_REFERER):
    """回傳 (status:int|None, body:str, err:str|None, fetched_at:str)。"""
    if OFFLINE:
        fn = CACHE_MAP.get(url)
        if fn and os.path.exists(os.path.join(CACHE_DIR, fn)):
            body = open(os.path.join(CACHE_DIR, fn), encoding="utf-8", errors="replace").read()
            return 200, body, "offline_cache", now_iso()
        return None, "", "offline_no_cache", now_iso()

    host = re.sub(r"^https?://", "", url).split("/")[0]
    # E-078：slot 預約（鎖內只做算術），避免多執行緒同讀舊值→同睡同發的突發
    with _gap_lock:
        slot = max(time.time(), _last_req.get(host, 0.0) + REQ_GAP)
        _last_req[host] = slot
    delay = slot - time.time()
    if delay > 0:
        time.sleep(delay)

    headers = {"User-Agent": CEC_UA, "Referer": referer, "Accept": "text/html,application/json,*/*"}
    last_err = None
    for attempt in range(HTTP_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT, context=SSL_CTX) as resp:
                    return resp.status, resp.read().decode("utf-8", "replace"), None, now_iso()
            except (ssl.SSLCertVerificationError, urllib.error.URLError):
                with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT, context=SSL_CTX_UNVERIFIED) as resp:
                    return resp.status, resp.read().decode("utf-8", "replace"), "ssl_fallback", now_iso()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), "http_%s" % e.code, now_iso()
        except Exception as e:  # 逾時／連線失敗等
            last_err = "%s: %s" % (type(e).__name__, e)
        if attempt < HTTP_RETRIES:
            time.sleep(1.0 * (attempt + 1))
    return None, "", last_err, now_iso()


# ── 名稱正規化（沿用 E-063 nkey 口徑）────────────────────────────
def nkey(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = s.translate(str.maketrans({"黄": "黃", "姗": "姍", "勲": "勳", "啓": "啟",
                                   "祐": "佑", "峯": "峰", "羣": "群", "爲": "為", "衆": "眾"}))
    return re.sub(r"[．.·‧\u00b7•\s]", "", s)


# ── 市長段：CEC TC 22 縣市片段 ─────────────────────────────────
def parse_cec_frag(html):
    """解析 CEC 縣市長片段：回 (cands{姓名:票數}, station{reported,total}|None)。"""
    cands, station = {}, None
    m = re.search(r"已送投票所數/總投票所數:\s*(\d+)\s*/\s*(\d+)", html)
    if m:
        station = {"reported": int(m.group(1)), "total": int(m.group(2))}
    for tr in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr.group(1), re.S)
        if len(cells) < 4:
            continue
        clean = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", " ").strip() for c in cells]
        no, name, votes = clean[0], clean[1], clean[3]
        if not name or not re.match(r"^\d+$", no):
            continue
        digits = re.sub(r"[^\d]", "", votes)
        if digits == "":
            continue
        cands[name] = int(digits)
    return cands, station


def segment_mayor():
    """回傳 dict：counties / station_report / unavailable / notes / fetched_at / status。"""
    t0 = time.time()
    counties, stations, unavailable, notes = {}, {}, [], []

    def one(code, name):
        serial = code + "0" * (17 - len(code))
        url = CEC_TC_PATTERN.format(serial=serial)
        status, body, err, ts = http_get(url)
        return name, status, body, err, ts

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(one, c, n): n for c, n in CODES.items()}
        deadline = t0 + SEG_DEADLINE
        for fut in as_completed(futs, timeout=SEG_DEADLINE):
            try:
                name, status, body, err, ts = fut.result()
            except Exception as e:
                unavailable.append(futs[fut])
                notes.append("%s: 例外 %s" % (futs[fut], type(e).__name__))
                continue
            if status != 200 or not body.strip():
                unavailable.append(name)
                notes.append("%s: HTTP %s (%s)" % (name, status, err))
                continue
            cands, station = parse_cec_frag(body)
            if not cands:
                unavailable.append(name)
                notes.append("%s: 片段無候選人列" % name)
                continue
            counties[name] = cands
            if station:
                stations[name] = station

    ok = len(counties) >= 1
    return {
        "status": "live" if ok else "unavailable",
        "counties": counties,
        "station_report": stations,
        "unavailable": unavailable,
        "notes": notes,
        "fetched_at": now_iso(),
        "duration_ms": int((time.time() - t0) * 1000),
    }


# ── 議員段：TVBS councilor.json（媒體彙整；CEC T1 404 未驗證）────
def load_roster():
    if not os.path.exists(ROSTER_PATH):
        return {}
    try:
        return json.load(open(ROSTER_PATH, encoding="utf-8")).get("counties", {})
    except Exception:
        return {}


def _roster_lookup(roster):
    """county -> {nkey: area}、county -> {nkey: 原始姓名}。"""
    by_area, by_name = {}, {}
    for county, info in roster.items():
        lm, ln = {}, {}
        for a in info.get("areas", []):
            for c in a.get("cands", []):
                lm[nkey(c["name"])] = a["name"]
                ln[nkey(c["name"])] = c["name"]
        by_area[county], by_name[county] = lm, ln
    return by_area, by_name


def _match_area(lm, ln, name):
    k = nkey(name)
    if k in lm:
        return lm[k], ln[k]
    close = difflib.get_close_matches(k, list(lm.keys()), n=1, cutoff=0.8)
    if close:
        return lm[close[0]], ln[close[0]]
    return None, None


def _parse_tvbs(body, by_area, by_name):
    """TVBS councilor.json → councils。回 (councils, matched, unmatched, county_hit)。"""
    payload = json.loads(body)
    rows = payload["voteCountingList"][0]["data"].get("byDistrict", [])
    councils, unmatched, county_hit = {}, [], {}
    elected = {}
    matched = 0
    for r in rows:
        county = r.get("districtName")
        if county not in by_area:
            continue
        lm, ln = by_area[county], by_name[county]
        for c in r.get("candidates", []):
            name = (c.get("profileName") or "").strip()
            votes = c.get("votes")
            if not name or votes is None:
                continue
            area, roster_name = _match_area(lm, ln, name)
            if area is None:
                unmatched.append(county + "/" + name)
                continue
            councils.setdefault(county, {}).setdefault(area, {})[roster_name] = int(votes)
            if c.get("elected"):
                elected.setdefault(county, {}).setdefault(area, []).append(roster_name)
            matched += 1
            county_hit[county] = county_hit.get(county, 0) + 1
    return councils, matched, unmatched, county_hit, elected


def _parse_et_html(body, county, by_area, by_name):
    """ETtoday A03 alderman HTML → {area: {name: votes}}。僅採有名有票的候選人列。"""
    lm, ln = by_area[county], by_name[county]
    out, matched, unmatched = {}, 0, []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr.group(1), re.S)
        if len(cells) < 3:
            continue
        name_txt = re.sub(r"<[^>]+>", "", cells[1]).replace("&nbsp;", " ").strip()
        vm = re.search(r"([\d,]+)\s*票", re.sub(r"<[^>]+>", "", cells[2]))
        nm = re.match(r"(\d+)[\.、\s]*(.+)", name_txt)
        if not vm or not nm:
            continue
        name = nm.group(2).strip()
        area, roster_name = _match_area(lm, ln, name)
        if area is None:
            unmatched.append(county + "/" + name)
            continue
        out.setdefault(area, {})[roster_name] = int(vm.group(1).replace(",", ""))
        matched += 1
    return out, matched, unmatched


def _load_council_cache():
    try:
        c = json.load(open(COUNCIL_CACHE_PATH, encoding="utf-8"))
        if time.time() - c.get("saved_at", 0) < COUNCIL_CACHE_TTL and c.get("councils"):
            return c
    except Exception:
        pass
    return None


def _save_council_cache(payload):
    tmp = COUNCIL_CACHE_PATH + ".tmp"
    json.dump(payload, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, COUNCIL_CACHE_PATH)


def segment_council():
    """多源優先序：TVBS JSON（首選）→ ETtoday A03 HTML（備援）。
    死源留痕不重打：CEC T1 實測 404；SETN 302；FTV 403；PTS 無姓名僅供交叉校對。"""
    t0 = time.time()
    roster = load_roster()
    by_area, by_name = _roster_lookup(roster)
    councils, unmatched, county_hit = {}, [], {}
    matched = 0
    source = None
    fetched_at = None
    note = ""

    chain = [
        {"id": "cec_t1", "role": "secondary", "kind": "council", "status": "dead",
         "reason": "三條候選片段實測 404；T1 serial（y/d/v）規則未還原，不再重打、不臆造路徑",
         "ts": None, "url": CEC_LOCAL_BASE + "/zh-TW/T1/{serial}.html"},
        {"id": "setn_council", "role": "secondary", "kind": "council", "status": "dead",
         "reason": "302 轉 IIS 錯誤頁，參數階梯未打通", "ts": None, "url": "https://www.setn.com/getcouncilmember"},
        {"id": "ftv_council", "role": "secondary", "kind": "council", "status": "dead",
         "reason": "403 Cloudflare 挑戰牆，依合規不繞過", "ts": None, "url": "https://campaign.ftvnews.com.tw"},
    ]

    # ① TVBS JSON（含候選人姓名＋黨名＋票數；5 分鐘內重用快取，避免 695KB 反覆抓取）
    cached = _load_council_cache()
    tvbs_ok = False
    if cached:
        councils = cached["councils"]
        elected = cached.get("elected", {})
        unmatched = cached.get("unmatched", [])
        county_hit = cached.get("county_hit", {})
        matched = cached["candidates"]
        source, fetched_at = cached["source"], cached["fetched_at"]
        tvbs_ok = matched > 0
        chain.append({"id": "tvbs_council", "role": "secondary", "kind": "council",
                      "status": "live" if tvbs_ok else "unavailable",
                      "reason": "重用 %ds 內快取" % COUNCIL_CACHE_TTL,
                      "ts": fetched_at, "url": TVBS_COUNCIL_URL, "cached": True})
    else:
        st, body, err, ts = http_get(TVBS_COUNCIL_URL, referer="https://news.tvbs.com.tw/events/2026election/")
        if st == 200:
            try:
                councils, matched, unmatched, county_hit, elected = _parse_tvbs(body, by_area, by_name)
                if matched > 0:
                    tvbs_ok = True
                    source, fetched_at = "tvbs_council", ts
                    _save_council_cache({"saved_at": time.time(), "councils": councils,
                                         "elected": elected,
                                         "unmatched": unmatched, "county_hit": county_hit,
                                         "candidates": matched, "source": source, "fetched_at": fetched_at})
            except Exception as e:
                err = "parse_%s" % type(e).__name__
        chain.append({"id": "tvbs_council", "role": "secondary", "kind": "council",
                      "status": "live" if tvbs_ok else "unavailable",
                      "reason": "" if tvbs_ok else (err or "無可對回名冊的候選人"),
                      "ts": ts, "url": TVBS_COUNCIL_URL})

    # ② ETtoday A03 HTML（TVBS 失敗時逐縣市備援；黨名為圖片代號，留空）
    et_ok = False
    if not tvbs_ok:
        et_total = 0
        for code, county in CODES.items():
            url = ET_ALDERMAN_PATTERN.format(code=code)
            st, body, err, ts = http_get(url, referer=ET_REFERER)
            if st != 200:
                continue
            try:
                rows, m, u = _parse_et_html(body, county, by_area, by_name)
                if rows:
                    councils.setdefault(county, {}).update(rows)
                    et_total += m
                    for name in u:
                        unmatched.append(name)
                    county_hit[county] = county_hit.get(county, 0) + m
            except Exception:
                continue
        if et_total > 0:
            et_ok, matched, source, fetched_at = True, et_total, "ettoday_alderman", ts
        chain.append({"id": "ettoday_alderman", "role": "secondary", "kind": "council",
                      "status": "live" if et_ok else "unavailable",
                      "reason": "" if et_ok else "A03 HTML 未含可對回名冊的候選人票數",
                      "ts": ts, "url": ET_ALDERMAN_PATTERN.format(code="{code}")})
    else:
        chain.append({"id": "ettoday_alderman", "role": "secondary", "kind": "council",
                      "status": "skipped", "reason": "TVBS 已提供可用票數，未觸發備援",
                      "ts": None, "url": ET_ALDERMAN_PATTERN.format(code="{code}")})

    # ③ PTS：候選人僅有號次無姓名，交叉校對用，不寫入票數、不請求
    chain.append({"id": "pts_council", "role": "crosscheck", "kind": "council",
                  "status": "crosscheck_only",
                  "reason": "候選人僅有 cand_no/tks，無姓名無政黨；須先補姓名對映才能落地，目前僅供交叉校對",
                  "ts": None, "url": PTS_COUNCIL_PATTERN.format(code="63000")})

    # 每縣市 coverage（依名冊選區數）
    areas_meta = []
    for county, info in roster.items():
        total_areas = len(info.get("areas", []))
        hit = county_hit.get(county, 0)
        areas_meta.append({
            "county": county,
            "status": "live" if hit > 0 else "pending",
            "districts_done": sum(1 for a in info.get("areas", [])
                                  if councils.get(county, {}).get(a["name"])),
            "districts_total": total_areas,
            "candidates": hit,
        })

    status = "live" if matched > 0 else "pending"
    if matched > 0:
        note = "議員票數來源：%s（媒體彙整，非中選會逐票公告）；CEC T1 片段實測 404 未接。" % source
    else:
        note = "議員逐票尚未取得可用來源；名冊見靜態資產，票格顯示待公布。"
    return {
        "status": status,
        "councils": councils,
        "elected": elected,
        "areas_meta": areas_meta,
        "candidates": matched,
        "unmatched": unmatched,
        "source": source,
        "source_chain": chain,
        "fetched_at": fetched_at,
        "note": note,
        "duration_ms": int((time.time() - t0) * 1000),
    }


# ── 公投段：CEC 2026-ref F1 全國片段 ────────────────────────────
def _td_numbers(table_html):
    out = []
    for td in re.findall(r"<td[^>]*>(.*?)</td>", table_html, re.S):
        txt = re.sub(r"<[^>]+>", "", td).replace(",", "").replace("&nbsp;", " ").strip()
        m = re.search(r"-?\d+(?:\.\d+)?", txt)
        out.append(float(m.group(0)) if m else None)
    return out


def segment_referendum():
    t0 = time.time()
    result = {
        "status": "pending", "source": None, "fetched_at": None, "url": CEC_REF_NATIONAL,
        "title": "核能政策複決（廢除「非核家園」）",
        "electorate": None, "threshold": 5001871,
        "yes": None, "no": None, "valid_votes": None, "invalid_votes": None,
        "total_votes": None, "turnout": None, "turnout_rate": None,
        "reported": None, "total": None, "threshold_pass": None,
        "note": "公投逐票尚未取得官方來源；yes/no 待公布，禁止補入推算數字。",
        "duration_ms": int((time.time() - t0) * 1000),
    }

    # 主文（question.html，靜態詮釋資料）
    q_status, q_body, _, _ = http_get(CEC_REF_QUESTION, referer=REF_REFERER)
    if q_status == 200:
        qm = re.search(r'vote-table-content">\s*(.*?)\s*</div>', q_body, re.S)
        if qm:
            result["title"] = re.sub(r"<[^>]+>", "", qm.group(1)).strip()

    status, body, err, ts = http_get(CEC_REF_NATIONAL, referer=REF_REFERER)
    if status != 200:
        result["note"] = "CEC 公投 F1 片段不可達（%s）；yes/no 維持 null。" % err
        result["duration_ms"] = int((time.time() - t0) * 1000)
        return result

    m = re.search(r"已送投票所數/總投票所數:\s*(\d+)\s*/\s*(\d+)", body)
    reported = int(m.group(1)) if m else None
    total = int(m.group(2)) if m else None

    tables = re.findall(r"<table[^>]*>(.*?)</table>", body, re.S)
    nums = [_td_numbers(t) for t in tables]

    def pick(tbl, idx):
        if tbl and len(tbl) > idx and tbl[idx] is not None:
            return int(tbl[idx]) if tbl[idx] == int(tbl[idx]) else tbl[idx]
        return None

    yes = no = valid = invalid = votes = elig_reported = turnout_rate = electorate = yes_pct = None
    if len(nums) >= 1:
        yes = pick(nums[0], 0); no = pick(nums[0], 1)
    if len(nums) >= 2:
        valid = pick(nums[1], 0); invalid = pick(nums[1], 1); votes = pick(nums[1], 2)
    if len(nums) >= 3:
        elig_reported = pick(nums[2], 0); turnout_rate = pick(nums[2], 1)
    if len(nums) >= 4:
        electorate = pick(nums[3], 0); yes_pct = pick(nums[3], 1)

    result.update({
        "status": "final" if (reported is not None and total is not None and reported >= total) else "counting",
        "source": "cec_ref", "source_label": "中央選舉委員會（CEC）公投計票",
        "endpoint": CEC_REF_NATIONAL, "fetched_at": ts,
        "yes": yes, "no": no, "valid_votes": valid, "invalid_votes": invalid,
        "total_votes": votes, "turnout": elig_reported, "turnout_rate": turnout_rate,
        "reported": reported, "total": total, "electorate": electorate,
        "yes_pct": yes_pct,
        "threshold_pass": None,  # 僅 final 且依法判定後由後端填入；開票中一律 null
        "note": "CEC 2026-ref F1 全國片段；開票進行中，通過與否尚未確定，最終以中選會公告為準。",
    })
    result["duration_ms"] = int((time.time() - t0) * 1000)
    return result


# ── 狀態（連敗計數／退避）────────────────────────────────────────
def load_state():
    try:
        return json.load(open(STATE_PATH, encoding="utf-8"))
    except Exception:
        return {"round": 0, "consecutive_fails": 0, "backoff_until": 0}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    json.dump(state, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


# ── 舊資料載入（降級保留）───────────────────────────────────────
def load_old():
    try:
        return json.load(open(DATA_PATH, encoding="utf-8"))
    except Exception:
        return {}


def validate(payload):
    """往返驗證：可解析、counties 為 dict；非 stale 時市長候選人數須 >0。"""
    try:
        txt = json.dumps(payload, ensure_ascii=False)
        back = json.loads(txt)
    except Exception as e:
        return False, "serialize_failed: %s" % e
    if not isinstance(back.get("counties"), dict):
        return False, "counties_not_dict"
    if back.get("__meta", {}).get("source") != "stale" and back.get("mayor_cand_count", 0) <= 0:
        return False, "mayor_empty_non_stale"
    return True, None


def atomic_write(payload):
    tmp = DATA_PATH + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    ok, err = validate(payload)
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, err
    os.replace(tmp, DATA_PATH)
    return True, None


def main():
    lockfh = acquire_lock()
    if lockfh is None:
        print("[E068] 已有實例在跑，退出。")
        return 0

    started = time.time()
    state = load_state()
    state["round"] += 1
    old = load_old()
    old_counties = old.get("counties") or {}
    old_stations = old.get("station_report") or {}
    old_councils = old.get("councils") or {}
    old_ref = old.get("referendum") or {}

    now_epoch = time.time()
    degraded = state["consecutive_fails"] >= 3 and now_epoch < state.get("backoff_until", 0)

    seg_out = {"mayor": None, "council": None, "referendum": None}
    last_error = None

    if degraded:
        last_error = "degraded: 連敗 %d 次，退避至 %s" % (
            state["consecutive_fails"],
            datetime.fromtimestamp(state["backoff_until"], CST).isoformat(timespec="seconds"))
    else:
        # 三段並發，各自硬截止；整輪 40s 硬截止
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {
                "mayor": ex.submit(segment_mayor),
                "council": ex.submit(segment_council),
                "referendum": ex.submit(segment_referendum),
            }
            remaining = dict(futs)
            while remaining and (time.time() - started) < ROUND_DEADLINE:
                for key in list(remaining):
                    fut = remaining[key]
                    if fut.done():
                        try:
                            seg_out[key] = fut.result()
                        except Exception as e:
                            seg_out[key] = {"status": "unavailable", "error": "%s: %s" % (type(e).__name__, e),
                                            "duration_ms": 0}
                            last_error = "segment_%s: %s" % (key, e)
                        del remaining[key]
                if remaining:
                    time.sleep(0.2)
            for key, fut in remaining.items():
                seg_out[key] = {"status": "timeout", "error": "round_deadline", "duration_ms": int(SEG_DEADLINE * 1000)}
                last_error = "segment_%s: timeout" % key

    mseg = seg_out["mayor"] or {}
    cseg = seg_out["council"] or {}
    rseg = seg_out["referendum"] or {}

    # ── 市長落地：新資料覆蓋舊值；缺漏縣市保留上一版，不縮減、不寫 0 ──
    mayor_ok = bool(mseg.get("counties"))
    if mayor_ok:
        # 逐候選人取 max：來源落後時不讓票數倒退；舊有候選人保留，不縮減、不寫 0
        counties = dict(old_counties)
        for cname, cands in mseg["counties"].items():
            prev = counties.get(cname) or {}
            merged = dict(prev)
            for nm, v in cands.items():
                try:
                    nv = int(v)
                    pv = prev.get(nm)
                    merged[nm] = max(nv, pv) if isinstance(pv, int) else nv
                except (TypeError, ValueError):
                    merged[nm] = v
            counties[cname] = merged
        stations = dict(old_stations)
        stations.update(mseg.get("station_report") or {})
        source = "cec"
    else:
        counties = old_counties
        stations = old_stations
        source = "stale"
        last_error = last_error or "mayor_segment_failed"

    # ── 議員落地 ──
    council_status = cseg.get("status", "pending")
    councils = cseg.get("councils") or old_councils if cseg else old_councils
    if not councils:
        councils = old_councils
    council_elected = (cseg.get("elected") if cseg else None) or (old.get("council_elected") if isinstance(old, dict) else None) or {}
    council_meta = {
        "status": council_status,
        "source": cseg.get("source"),
        "fetched_at": cseg.get("fetched_at"),
        "areas": cseg.get("areas_meta", []),
        "candidates": cseg.get("candidates", 0),
        "source_chain": cseg.get("source_chain", []),
        "unmatched": cseg.get("unmatched", []),
        "note": cseg.get("note", "議員來源尚未驗證。"),
    }

    # ── 公投落地 ──
    ref_status = rseg.get("status", "pending")
    referendum = dict(old_ref) if old_ref else {}
    referendum.update({
        "id": "REF-22",
        "case": "第22案",
        "title": rseg.get("title") or referendum.get("title"),
        "status": ref_status,
        "yes": rseg.get("yes"),
        "no": rseg.get("no"),
        "valid_votes": rseg.get("valid_votes"),
        "invalid_votes": rseg.get("invalid_votes"),
        "total_votes": rseg.get("total_votes"),
        "turnout": rseg.get("turnout"),
        "turnout_rate": rseg.get("turnout_rate"),
        "reported": rseg.get("reported"),
        "total": rseg.get("total"),
        "electorate": rseg.get("electorate"),
        "threshold": rseg.get("threshold", 5001871),
        "threshold_pass": rseg.get("threshold_pass"),
        "source": rseg.get("source"),
        "ts": rseg.get("fetched_at"),
        "fetched_at": rseg.get("fetched_at"),
        "url": rseg.get("url"),
        "note": rseg.get("note"),
    })
    referendum["cases"] = [dict(referendum)]

    # 既有前端契約 __ref:{yes,no}（兵部 §3.4 形狀，向後相容）
    __ref = {
        "case": referendum["case"],
        "topic": referendum["title"],
        "status": ref_status,
        "yes": referendum["yes"],
        "no": referendum["no"],
        "valid": referendum["valid_votes"],
        "invalid": referendum["invalid_votes"],
        "votes_cast": referendum["total_votes"],
        "electorate": referendum["electorate"],
        "threshold": referendum["threshold"],
        "reported_stations": referendum["reported"],
        "total_stations": referendum["total"],
        "source": referendum["source"],
        "source_label": rseg.get("source_label"),
        "endpoint": referendum["url"],
        "fetched_at": referendum["fetched_at"],
        "note": referendum["note"],
    }

    # 發布狀態（由獨立背景 publish worker 寫入；collector 不阻塞推送）
    publish = {"status": "local", "note": "尚未發布（本機落地階段）"}
    try:
        publish = json.load(open(PUBLISH_STATE_PATH, encoding="utf-8"))
    except Exception:
        pass

    # ── 完成度 coverage ──
    mayor_done = sum(1 for v in counties.values() if isinstance(v, dict) and sum(v.values()) > 0)
    coverage = {
        "mayor": {"done": mayor_done, "total": 22, "status": "live" if mayor_ok else "stale",
                  "note": "%d/22 縣市有票數" % mayor_done},
        "council": {"done": sum(1 for a in council_meta["areas"] if a["status"] == "live"),
                    "total": 22, "candidates": council_meta["candidates"], "status": council_status},
        "referendum": {"status": ref_status, "reported": referendum["reported"], "total": referendum["total"]},
    }

    mayor_cand_count = sum(len(v) for v in counties.values() if isinstance(v, dict))
    council_cand_count = council_meta["candidates"]

    sources = [
        {"id": "cec", "role": "primary", "kind": "mayor", "status": "live" if mayor_ok else "stale",
         "ts": mseg.get("fetched_at"), "weight": 1.0,
         "url": CEC_TC_PATTERN.format(serial="{17碼serial}")},
    ]
    for s in cseg.get("source_chain", []):
        s["weight"] = 0.0
        if s["id"] == cseg.get("source"):
            s["label"] = "議員票數來源（媒體彙整，非中選會逐票）"
        sources.append(s)
    sources.append({"id": "cec_ref", "role": "secondary", "kind": "referendum", "status": ref_status,
                    "ts": rseg.get("fetched_at"), "weight": 1.0, "url": CEC_REF_NATIONAL})

    fails_this_round = 0 if mayor_ok else state["consecutive_fails"] + 1
    heartbeat = {
        "round": state["round"],
        "started_at": now_iso(),
        "finished_at": now_iso(),
        "duration_ms": int((time.time() - started) * 1000),
        "mayor_ok": mayor_ok,
        "council_status": council_status,
        "referendum_status": ref_status,
        "consecutive_fails": fails_this_round,
        "degraded": degraded,
        "last_error": last_error,
        "segments": {
            "mayor": {"status": mseg.get("status"), "duration_ms": mseg.get("duration_ms"),
                      "unavailable": mseg.get("unavailable", [])},
            "council": {"status": council_status, "duration_ms": cseg.get("duration_ms")},
            "referendum": {"status": ref_status, "duration_ms": rseg.get("duration_ms")},
        },
    }

    payload = {
        "generated": now_str(),
        "__meta": {
            "schema_version": "2.0",
            "source": source,
            "ts": now_iso(),
            "source_label": "中央選舉委員會（CEC）官方計票" if source == "cec" else "上次成功抓取結果（已降級保留）",
            "sources": sources,
            "heartbeat": heartbeat,
            "coverage": coverage,
            "publish": publish,
            "cec_attempt": {
                "attempted": 22,
                "ok": len(mseg.get("counties", {})),
                "unavailable": len(mseg.get("unavailable", [])),
                "failed_counties": mseg.get("unavailable", []),
                "notes": mseg.get("notes", []),
                "fetched_at": mseg.get("fetched_at"),
            },
            "note": "市長：CEC TC 片段；議員：TVBS 彙整（CEC T1 404）；公投：CEC 2026-ref F1。最終結果以中選會公告為準。",
        },
        "counties": counties,
        "councils": councils,
        "council_elected": council_elected,
        "council_meta": council_meta,
        "mayor_cand_count": mayor_cand_count,
        "council_cand_count": council_cand_count,
        "referendum": referendum,
        "__ref": __ref,
        "coverage": coverage,
        "station_report": stations,
        "ftv_num_kind": old.get("ftv_num_kind", "vote"),
    }

    ok, err = atomic_write(payload)
    if not ok:
        # 寫入驗證失敗：保留舊檔，更新狀態計失敗
        state["consecutive_fails"] += 1
        save_state(state)
        print("[E068] 寫入驗證失敗：%s（舊檔保留）" % err)
        return 1

    # ── 連敗／退避更新 ──
    if mayor_ok:
        state["consecutive_fails"] = 0
        state["backoff_until"] = 0
    else:
        state["consecutive_fails"] += 1
        if state["consecutive_fails"] >= 3:
            state["backoff_until"] = time.time() + BACKOFF_LONG
        elif state["consecutive_fails"] >= 2:
            state["backoff_until"] = time.time() + BACKOFF_SHORT
    save_state(state)

    print("[E068] round=%d source=%s mayor=%d/%d council=%s(%d) ref=%s dur=%dms fails=%d" % (
        state["round"], source, mayor_done, 22, council_status, council_cand_count,
        ref_status, heartbeat["duration_ms"], state["consecutive_fails"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
