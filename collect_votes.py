# -*- coding: utf-8 -*-
"""即時票數收集器：抓 ETtoday 東森開票（市長＋議員），產出 vote_data.json。
- 市長／公投：ballotReport.php7 一次抓全台
- 議員：每個縣市一個 fragment（cec_data/json/html_alderman_<code>_A03.html）
只用公開頁面，不繞驗證；數字原樣轉錄，不推算。
"""
import json, os, re, subprocess, time, unicodedata, difflib
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
E = 'https://www.ettoday.net/events/election2026/'
H = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36',
     'Referer': 'https://www.ettoday.net/events/election2026/alderman.php7'}
CODES = {'63000': '臺北市', '65000': '新北市', '68000': '桃園市', '66000': '臺中市', '67000': '臺南市', '64000': '高雄市',
         '10017': '基隆市', '10018': '新竹市', '10004': '新竹縣', '10005': '苗栗縣', '10007': '彰化縣', '10008': '南投縣',
         '10009': '雲林縣', '10020': '嘉義市', '10010': '嘉義縣', '10013': '屏東縣', '10002': '宜蘭縣', '10015': '花蓮縣',
         '10014': '臺東縣', '10016': '澎湖縣', '09020': '金門縣', '09007': '連江縣'}


def fetch(url):
    """只接受 HTTP 200 且非空頁；404／5xx 一律視為失敗，避免靜默回傳 0 票。"""
    for _ in range(2):
        r = subprocess.run(['curl', '-sL', '-m', '25', '-H', 'User-Agent: '+H['User-Agent'],
                            '-H', 'Referer: '+H['Referer'], '-w', '\n%{http_code}', url],
                           capture_output=True)
        if r.returncode == 0:
            raw = r.stdout.decode('utf-8', 'replace')
            body, _, code = raw.rpartition('\n')
            if code.strip() == '200' and len(body) > 2000:
                return body
        time.sleep(1)
    return ''


def try_cec():
    """中選會官方票數；開票後才提供，抓不到回 (None, 'unavailable')。"""
    for u in ('https://vote.cec.gov.tw/2026-local/api/v1/votes.json',
              'https://vote.cec.gov.tw/2026-local/assets/data/votes.json'):
        raw = fetch(u)
        if raw.lstrip()[:1] in ('{', '['):
            try:
                return json.loads(raw), 'ok'
            except Exception:
                pass
    return None, 'unavailable'


def norm(s):
    return s.replace('台', '臺').replace(' ', '').strip()


def nkey(s):
    """姓名正規化：統一全形、去掉間隔號與空白、常見異體字歸一，供跨來源比對。"""
    s = unicodedata.normalize('NFKC', s)
    s = s.translate(str.maketrans({'黄': '黃', '姗': '姍', '勲': '勳', '啓': '啟', '祐': '佑',
                                   '峯': '峰', '羣': '群', '爲': '為', '衆': '眾'}))
    return re.sub(r'[．.·‧\u00b7•\s]', '', s)


def match_name(scraped, data_names):
    """把抓來的姓名對回名單上的寫法（異體字、間隔號、空白差異）。"""
    n = nkey(scraped)
    for d in data_names:
        if nkey(d) == n:
            return d
    close = difflib.get_close_matches(n, [nkey(d) for d in data_names], n=1, cutoff=0.75)
    if close:
        for d in data_names:
            if nkey(d) == close[0]:
                return d
    return scraped


def parse_mayor_frag(html):
    total = {}
    for rm in re.finditer(r'<td>\s*(\d+)\.\s*([^<]+?)\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*</td>', html, re.S):
        name = rm.group(2).strip()
        total[name] = total.get(name, 0) + int(rm.group(3).replace(',', ''))
    return total


def parse_mayor(html):
    out, ref = {}, {}
    i = html.find('id="mayor"')
    if i > 0:
        seg = html[i:html.find('id="ref"') if html.find('id="ref"') > i else len(html)]
        chunks = seg.split('<div class="box_0"')
        for ch in chunks[1:]:
            m = re.search(r'class="title s_1">([^<]+)', ch)
            if not m:
                continue
            county = norm(m.group(1))
            for pm in re.finditer(r'class="name">(.*?)</div>.*?class="num">(.*?)</div>', ch, re.S):
                nm = re.sub(r'<[^>]+>', '', pm.group(1))
                nm = re.sub(r'\s+', ' ', nm).strip()
                mm = re.match(r'(\d+)\.\s*(.+)', nm)
                vm = re.search(r'([\d,]+)\s*票', pm.group(2))
                if mm and vm:
                    out.setdefault(county, {})[mm.group(2).strip()] = int(vm.group(1).replace(',', ''))
    # 公投（頁面只給百分比與票數時才採用，抓不到就略過）
    for m in re.finditer(r'有效同意票[^0-9]{0,20}([\d,]+)', html):
        pass
    return out, ref


def parse_ald(html, data_c):
    areas = []
    for m in re.finditer(r'<!--\s*第(\d+)區 開始-->', html):
        areas.append((int(m.group(1)), m.end()))
    tables = []
    for idx, (no, start) in enumerate(areas):
        end = areas[idx + 1][1] if idx + 1 < len(areas) else len(html)
        chunk = html[start:end]
        cands = {}
        for rm in re.finditer(r'<td[^>]*>\s*(\d+)\.\s*([^<]+?)\s*</td>\s*<td>\s*([\d,]+)\s*票', chunk, re.S):
            cands[rm.group(2).strip()] = int(rm.group(3).replace(',', ''))
        if cands:
            tables.append((no, cands))
    out = {}
    for no, cands in tables:
        best, score = None, -1
        for a in data_c:
            inter = len(set(cands) & {c['name'] for c in a['cands']})
            if inter > score:
                best, score = a, inter
        if best and score > 0:
            out.setdefault(best['name_needed'] if 'name_needed' in best else best['name'], cands)
    return out


def main():
    data_c = json.load(open(os.path.join(BASE, 'data_council.json')))
    def mayor_one(code):
        return CODES[code], fetch(E + f'cec_data/json/html_mayor_{code}_A02.html')
    with ThreadPoolExecutor(8) as ex:
        mayors = {c: parse_mayor_frag(h) for c, h in ex.map(mayor_one, CODES.keys())}

    council = {}
    def one(code):
        county = CODES[code]
        html = fetch(E + f'cec_data/json/html_alderman_{code}_A03.html')
        return county, html
    with ThreadPoolExecutor(8) as ex:
        frags = dict(ex.map(one, CODES.keys()))

    for county, html in frags.items():
        dc = next(x for x in data_c if x['county'] == county)['areas']
        rows = []
        for m in re.finditer(r'<!--\s*第(\d+)區 開始-->', html):
            rows.append((int(m.group(1)), m.end()))
        for idx, (no, start) in enumerate(rows):
            end = rows[idx + 1][1] if idx + 1 < len(rows) else len(html)
            chunk = html[start:end]
            cands = {}
            for rm in re.finditer(r'<td[^>]*>\s*(\d+)\.\s*([^<]+?)\s*</td>\s*<td>\s*([\d,]+)\s*票', chunk, re.S):
                cands[rm.group(2).strip()] = int(rm.group(3).replace(',', ''))
            if not cands:
                continue
            best, score = None, -1
            for a in dc:
                inter = len(set(cands) & {c['name'] for c in a['cands']})
                if inter > score:
                    best, score = a, inter
            if (not best or score == 0) and 1 <= no <= len(dc):
                best, score = dc[no - 1], 1
            if best and score > 0:
                names = [z['name'] for z in best['cands']]
                cands = {match_name(k, names): v for k, v in cands.items()}
                council.setdefault(county, {})[best['name']] = cands

    # 中選會接口目前不存在（vote.cec.gov.tw/2026-local/api/*.json 實測 403），先停用；
    # 待確認可用端點後再把 CEC_ENABLED 打開，避免每次都打兩支 403。
    CEC_ENABLED = False
    cec, cec_state = (try_cec() if CEC_ENABLED else (None, 'disabled'))
    if isinstance(cec, dict) and isinstance(cec.get('counties'), dict):
        for county, cands in cec['counties'].items():
            for name, v in cands.items():
                mayors.setdefault(county, {})[name] = v
        cec_state = 'merged'

    payload = {
        "generated": time.strftime('%Y-%m-%d %H:%M:%S'),
        "__meta": {"source": "ETtoday 東森即時開票（各家電視台報票）" + ("＋中選會官方" if cec_state == 'merged' else ""),
                   "ts": time.strftime('%H:%M:%S'), "cec": cec_state,
                   "note": "非中選會公告；最終結果以中選會為準"},
        "counties": mayors,
        "councils": council,
        "mayor_cand_count": sum(len(v) for v in mayors.values()),
        "council_cand_count": sum(len(v) for a in council.values() for v in a.values()),
    }
    # 防呆：來源全掛時不可覆蓋既有票數（否則整站靜默歸零）
    if payload['mayor_cand_count'] == 0 or payload['council_cand_count'] == 0:
        print('FAIL 來源異常：市長 %d 人／議員 %d 人，保留舊 vote_data.json' %
              (payload['mayor_cand_count'], payload['council_cand_count']))
        raise SystemExit(1)
    json.dump(payload, open(os.path.join(BASE, 'vote_data.json'), 'w'), ensure_ascii=False)
    print('mayor', payload['mayor_cand_count'], 'council', payload['council_cand_count'], payload['generated'])


if __name__ == '__main__':
    main()
