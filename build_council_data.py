# -*- coding: utf-8 -*-
"""由選舉黃頁（olc.tw）抓下來的名單，產出議員區塊用的 data_council.json。
肖像一律用中選會候選人登記照（經選舉黃頁轉存），不使用生成圖。
"""
import json, os, re, hashlib

BASE = os.path.dirname(os.path.abspath(__file__))
D = json.load(open('/tmp/olc_council.json'))
MAP = json.load(open('/tmp/mc_map.json'))

CODE = {'臺北市': 'TPE', '新北市': 'NTP', '桃園市': 'TYN', '臺中市': 'TXG', '臺南市': 'TNN', '高雄市': 'KHH',
        '基隆市': 'KEL', '新竹市': 'HCS', '嘉義市': 'CYI', '新竹縣': 'HCU', '苗栗縣': 'MIA', '彰化縣': 'CHA',
        '南投縣': 'NAN', '雲林縣': 'YUN', '嘉義縣': 'CYQ', '屏東縣': 'PIF', '宜蘭縣': 'ILA', '花蓮縣': 'HUA',
        '臺東縣': 'TTT', '澎湖縣': 'PEN', '金門縣': 'KIN', '連江縣': 'LNN'}
SEATS = {'臺北市': 61, '新北市': 68, '桃園市': 65, '臺中市': 65, '臺南市': 57, '高雄市': 65,
         '基隆市': 32, '宜蘭縣': 34, '新竹縣': 37, '新竹市': 35, '苗栗縣': 38, '彰化縣': 55,
         '南投縣': 37, '雲林縣': 45, '嘉義縣': 37, '嘉義市': 23, '屏東縣': 55, '臺東縣': 30,
         '花蓮縣': 33, '澎湖縣': 19, '金門縣': 19, '連江縣': 9}
ORDER = ['臺北市', '新北市', '桃園市', '臺中市', '臺南市', '高雄市',
         '基隆市', '宜蘭縣', '新竹縣', '新竹市', '苗栗縣', '彰化縣', '南投縣', '雲林縣',
         '嘉義縣', '嘉義市', '屏東縣', '臺東縣', '花蓮縣', '澎湖縣', '金門縣', '連江縣']
PC = {'中國國民黨': '#0B2C8A', '民主進步黨': '#1B9431', '台灣民眾黨': '#28C8C8', '時代力量': '#F6C500',
      '台灣基進': '#B22222', '親民黨': '#F97316', '新黨': '#E6B800', '台灣綠黨': '#3CB371',
      '社會民主黨': '#E91E63', '台聯黨': '#C69E6A', '勞動黨': '#D32F2F', '左翼聯盟': '#C0392B',
      '無': '#8A8A8A', '無黨籍': '#8A8A8A', '無黨團結聯盟': '#757575'}
PAL = ['#5B8DEF', '#8E7CC3', '#4DA3A3', '#C08A3E', '#7A9E4E', '#B45F8C', '#5F8FA8', '#9C7A56']

def color(party):
    p = re.sub(r'[\s\t]+', '', party or '無')
    if p in PC: return PC[p]
    i = int(hashlib.md5(p.encode()).hexdigest(), 16) % len(PAL)
    return PAL[i]

merge = {}
for kind, cs in D.items():
    for county, c in cs.items():
        merge[county] = (kind, c)

out = []
missing = 0
for county in ORDER:
    if county not in merge:
        print('缺少', county); continue
    kind, c = merge[county]
    areas = []
    for ai, a in enumerate(c['areas'], 1):
        cands = []
        for q in a['cands']:
            no = str(q['no'] or '').strip()
            fn = MAP.get(f"{county}|{a['area']}|{q['name']}")
            path = os.path.join(BASE, 'img', 'mc', fn) if fn else ''
            img = 'img/mc/' + fn if os.path.exists(path) else None
            if not img: missing += 1
            cands.append({'no': no, 'name': q['name'].strip(), 'party': (q['party'] or '無').strip(),
                          'color': color(q['party']), 'img': img})
        cands.sort(key=lambda x: (int(x['no']) if x['no'].isdigit() else 999, x['name']))
        areas.append({'name': a['area'], 'cands': cands})
    def akey(a):
        m = re.search(r'(\d+)', a['name'])
        return (int(m.group(1)) if m else 99, a['name'])
    areas.sort(key=akey)
    out.append({'county': county, 'kind': kind, 'seats': SEATS.get(county, 0),
                'count': sum(len(a['cands']) for a in areas), 'areas': areas})

json.dump(out, open(os.path.join(BASE, 'data_council.json'), 'w'), ensure_ascii=False)
print('counties', len(out), 'cands', sum(x['count'] for x in out), '缺圖', missing,
      'areas', sum(len(x['areas']) for x in out))
