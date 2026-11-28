import json, os, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
d = json.load(open('/tmp/cands_img4.json'))

for x in d:
    for c in x['cands']:
        c['img'] = ('img/' + c['img']) if c.get('img') else None

PAYLOAD = {
    "generated": "2026-11-28 13:20 (UTC+8)",
    "election": {
        "name": "115 年地方公職人員選舉（九合一）",
        "voteDay": "2026-11-28",
        "open": "08:00", "close": "16:00",
        "seats": 11051,
        "electorate": 19576028,
        "counties": 22
    },
    "referendum": {
        "case": "第22案",
        "topic": "核能政策複決（廢除「非核家園」）",
        "electorate": 20007484,
        "threshold": 5001871,
        "note": "立法院 2026-08-14 通過、中選會 2026-08-28 審定成案，與九合一併同投票。主文全文與理由書以中選會投票公報為準。"
    },
    "counties": d
}
DATA_JSON = json.dumps(PAYLOAD, ensure_ascii=False, separators=(',', ':'))

HTML = open(os.path.join(BASE, 'template.html'), encoding='utf-8').read()
HTML = HTML.replace('/*__DATA__*/', 'const DATA = ' + DATA_JSON + ';')
out = os.path.join(BASE, '115年九合一開票匯總.html')
open(out, 'w', encoding='utf-8').write(HTML)
print('written', out, len(HTML))
