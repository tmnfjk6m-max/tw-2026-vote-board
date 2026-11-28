# -*- coding: utf-8 -*-
"""產生 vote_data.json 的資料指紋（只算票數，不含抓取時間）。"""
import hashlib
import json
import sys

d = json.load(open(sys.argv[1]))
key = json.dumps({'c': d.get('counties'), 'a': d.get('councils')}, sort_keys=True)
print(hashlib.sha1(key.encode()).hexdigest()[:12])
