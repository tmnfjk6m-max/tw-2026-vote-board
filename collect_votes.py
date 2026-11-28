# -*- coding: utf-8 -*-
"""即時票數收集器 v2（2026-11-28 修正）

問題：v1 抓 ETtoday 的舊片段（A01/A02/A03 html 細節頁），該批片段已停用／陳舊，票數全為 0，
      等於把「0」當真實票數覆蓋全站，屬致命錯誤。

現在：
- 市長：ETtoday 官方開票 JSON（`cec_data/json/html_ballotReport_A05.json?ts=`），
        結構化、每分鐘更新（實測 17:36→17:37 更新一次，蔣萬安 380,678→381,324）。
        涵蓋 22 縣市、81 位市長候選人，含 number / name / party / votes / vote_rate / elected。
- 議員：ET 的 JSON 只給政黨席次彙總（councilor_seats），沒有逐候選人票數；
        CEC 官方節點樹與 TVBS 公開 JSON 對一般 HTTP 客戶端回 403（防盜鏈／WAF）。
        因此議員改走「有數才算」：解析 ET 議員片段，全部為 0 就**不輸出 councils 鍵**，
        由頁面顯示「—（尚未公布）」，絕不以 0 冒充。

設計原則：
1. 不推算、不插值、不以百分比反推票數。
2. 來源失效或全 0 → 不覆蓋既有好資料（保留上一版並標 stale）。
3. 只讀公開頁面，不繞驗證、不破防盜鏈；每輪請求 ≤ 25 次。
"""
import difflib
import hashlib
import json
import os
import re
import subprocess
import time
import unicodedata

BASE = os.path.dirname(os.path.abspath(__file__))
ET = 'https://www.ettoday.net/events/election2026/'
JSON_URL = ET + 'cec_data/json/html_ballotReport_A05.json?ts=%d'
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

CODES = {'63000': '臺北市', '65000': '新北市', '68000': '桃園市', '66000': '臺中市', '67000': '臺南市',
         '64000': '高雄市', '10017': '基隆市', '10018': '新竹市', '10004': '新竹縣', '10005': '苗栗縣',
         '10007': '彰化縣', '10008': '南投縣', '10009': '雲林縣', '10020': '嘉義市', '10010': '嘉義縣',
         '10013': '屏東縣', '10002': '宜蘭縣', '10015': '花蓮縣', '10014': '臺東縣', '10016': '澎湖縣',
         '09020': '金門縣', '09007': '連江縣'}


def fetch(url, referer=ET + 'ballotReport.php7', timeout=25):
    """回傳 (body, http_code)；非 200 或太短一律視為失敗，避免靜默回傳 0 票。"""
    for _ in range(2):
        r = subprocess.run(['curl', '-s', '-m', str(timeout), '--compressed',
                            '-H', 'User-Agent: ' + UA,
                            '-H', 'Referer: ' + referer,
                            '-H', 'Accept: */*',
                            '-H', 'Accept-Language: zh-TW,zh;q=0.9',
                            url, '-w', '\n%{http_code}'], capture_output=True)
        if r.returncode == 0:
            raw = r.stdout.decode('utf-8', 'replace')
            body, _, code = raw.rpartition('\n')
            if code.strip() == '200' and len(body) > 500:
                return body, 200
        time.sleep(1)
    return '', 0


def norm_county(s):
    return (s or '').replace('台', '臺').replace(' ', '').strip()


def nkey(s):
    s = unicodedata.normalize('NFKC', s or '')
    s = s.translate(str.maketrans({'黄': '黃', '姗': '姍', '勲': '勳', '啓': '啟', '祐': '佑',
                                   '峯': '峰', '羣': '群', '爲': '為', '衆': '眾'}))
    return re.sub(r'[．.·‧\u00b7•\s]', '', s)


def match_name(scraped, names):
    n = nkey(scraped)
    for d in names:
        if nkey(d) == n:
            return d
    close = difflib.get_close_matches(n, [nkey(d) for d in names], n=1, cutoff=0.75)
    if close:
        for d in names:
            if nkey(d) == close[0]:
                return d
    return None


def collect_mayor(data_mayor):
    body, code = fetch(JSON_URL % int(time.time() * 1000))
    if code != 200:
        return None, 'mayor http %s' % code
    try:
        d = json.loads(body)
    except Exception as e:
        return None, 'mayor json %s' % e
    if not isinstance(d.get('cities'), dict):
        return None, 'mayor schema'

    out, unmatched = {}, []
    for city in d['cities'].values():
        county = norm_county(city.get('name'))
        board = next((x for x in data_mayor if norm_county(x['county']) == county), None)
        names = [c['name'] for c in board['cands']] if board else []
        for c in city.get('mayor', {}).get('candidates', []):
            nm = match_name(c.get('name'), names) or c.get('name')
            if names and nm not in names:
                unmatched.append('%s/%s' % (county, c.get('name')))
            if c.get('votes') is None:
                continue
            out.setdefault(county, {})[nm] = int(c['votes'])
    meta = {'updated_at': d.get('updated_at'), 'status': d.get('status'),
            'unmatched': unmatched}
    return out, meta


def parse_ald(text):
    """議員片段：以 <!--第NN區 開始--> 切段，抓 `號.姓名` + `票數`。"""
    areas = [(int(m.group(1)), m.end()) for m in re.finditer(r'<!--\s*第(\d+)區 開始-->', text)]
    res = {}
    for idx, (no, start) in enumerate(areas):
        end = areas[idx + 1][1] if idx + 1 < len(areas) else len(text)
        chunk = text[start:end]
        rows = re.findall(r'<td[^>]*>\s*(\d+)\.\s*([^<]+?)\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*票',
                          chunk, re.S)
        if rows:
            res[no] = {re.sub(r'\s+', '', n): int(v.replace(',', '')) for _, n, v in rows}
    return res


def collect_council(data_council):
    """只有當解析出的票數總和 > 0 才回傳；全 0 視為尚未公布。"""
    total, out = 0, {}
    for code, county in CODES.items():
        body, _ = fetch(ET + 'cec_data/json/html_alderman_%s_A02.html' % code,
                        referer=ET + 'alderman.php7', timeout=20)
        if not body:
            continue
        parsed = parse_ald(body)
        if not parsed:
            continue
        board = next((x for x in data_council if norm_county(x['county']) == norm_county(county)), None)
        if not board:
            continue
        for area_no, cands in parsed.items():
            if not cands:
                continue
            total += sum(cands.values())
            area = board['areas'][area_no - 1] if 1 <= area_no <= len(board['areas']) else None
            if not area:
                continue
            names = [c['name'] for c in area['cands']]
            merged = {}
            for nm, v in cands.items():
                merged[match_name(nm, names) or nm] = v
            out.setdefault(county, {})[area['name']] = merged
    return (out if total > 0 else None), total


def main():
    data_mayor = json.load(open(os.path.join(BASE, 'data_mayor.json')))
    data_council = json.load(open(os.path.join(BASE, 'data_council.json')))

    counties, mmeta = collect_mayor(data_mayor)
    if not counties:
        print('FAIL 市長來源異常：%s，保留舊 vote_data.json' % mmeta)
        raise SystemExit(1)
    total_mayor = sum(len(v) for v in counties.values())
    if total_mayor < 78:  # 81 人，容許極少數缺漏
        print('FAIL 市長人數異常 %d<78，保留舊檔' % total_mayor)
        raise SystemExit(1)

    councils, ctotal = collect_council(data_council)

    payload = {
        'generated': time.strftime('%Y-%m-%d %H:%M:%S'),
        '__meta': {
            'source': 'ETtoday 東森即時開票（各家電視台報票）',
            'updated_at': mmeta.get('updated_at'),
            'status': mmeta.get('status'),
            'fetched_at': time.strftime('%H:%M:%S'),
            'mayor': 'ok',
            'council': ('ok' if councils else 'pending'),
            'council_note': ('' if councils else '議員逐候選人票數尚未公布（ET／CEC／TVBS 皆無可用數字）'),
            'unmatched': mmeta.get('unmatched', []),
            'note': '非中選會公告；最終結果以中選會為準',
        },
        'counties': counties,
        'mayor_cand_count': total_mayor,
    }
    if councils:
        payload['councils'] = councils
        payload['council_cand_count'] = sum(len(v) for a in councils.values() for v in a.values())

    path = os.path.join(BASE, 'vote_data.json')
    old = None
    if os.path.exists(path):
        try:
            old = json.load(open(path))
        except Exception:
            old = None
    old_total = sum(sum(v.values()) for v in old['counties'].values()) if old and old.get('counties') else 0
    new_total = sum(sum(v.values()) for v in counties.values())
    if old_total > 0 and new_total < old_total * 0.5:
        print('WARN 票數大幅回退（舊 %d → 新 %d），保留舊檔' % (old_total, new_total))
        raise SystemExit(1)
    if old:
        json.dump(old, open(path + '.bak', 'w'), ensure_ascii=False)

    json.dump(payload, open(path, 'w'), ensure_ascii=False, indent=1)
    h = hashlib.sha1(json.dumps(payload.get('counties'), sort_keys=True).encode()).hexdigest()[:10]
    print('mayor %d 人 / 議員 %s / 票數合計 %d / ET更新 %s / hash %s'
          % (total_mayor, ('%d 人' % payload.get('council_cand_count')) if councils else 'pending',
             new_total, mmeta.get('updated_at'), h))


if __name__ == '__main__':
    main()
