# -*- coding: utf-8 -*-
"""把繁體成品改造成單頁雙語：內嵌字表，依瀏覽器語言自動切換。
用法：python3 build_bilingual.py  （在 build.py 之後執行）
輸出：115年九合一開票匯總.html（同頁雙語）＋ zh-hans/index.html（舊連結轉址）
"""
import re, os, json, zhconv

SRC = '115年九合一開票匯總.html'
h = open(SRC, encoding='utf-8').read()

# 1) 收集需要轉換的字（只取文件內實際出現的 CJK 字）
cjk = set(re.findall(r'[\u4e00-\u9fa5]', h))
pairs = {}
for ch in cjk:
    s = zhconv.convert(ch, 'zh-hans')
    if s != ch:
        pairs[ch] = s
print('字表', len(pairs))

# 2) 換掉語言切換鈕為「同頁切換」
h = h.replace('<a class="btn" id="langSw" href="zh-hans/index.html" hreflang="zh-Hans">简体版</a>',
              '<a class="btn" id="langSw" href="?lang=zh-Hans">简体</a>')

ZH = json.dumps(pairs, ensure_ascii=False, separators=(',', ':'))

SCRIPT = '''
<script>
/* 同頁雙語：依瀏覽器語言自動切換，無須選擇 */
(function(){
  var ZH = __ZH__;
  var q = new URLSearchParams(location.search).get('lang');
  var nav = navigator.language || 'zh-TW';
  var mode = q ? (/hans|cn|sg/i.test(q) ? 's' : 't')
               : (/^(zh(-|_)?(cn|sg|hans)|zh-cn)/i.test(nav) ? 's' : 't');
  function conv(s){ return s.replace(/[\\u4e00-\\u9fa5]/g, function(c){ return ZH[c] || c; }); }
  function walk(root){
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false), n, arr=[];
    while (n = w.nextNode()){
      if (n.parentNode && /^(SCRIPT|STYLE)$/.test(n.parentNode.nodeName)) continue;
      if (n.nodeValue && /[\\u4e00-\\u9fa5]/.test(n.nodeValue)) arr.push(n);
    }
    arr.forEach(function(t){ t.nodeValue = conv(t.nodeValue); });
    var ATTR = ['alt','title','placeholder','aria-label','content'];
    document.querySelectorAll('*').forEach(function(el){
      ATTR.forEach(function(a){
        var v = el.getAttribute(a);
        if (v && /[\u4e00-\u9fa5]/.test(v)) el.setAttribute(a, conv(v));
      });
    });
  }
  function apply(){
    if (mode !== 's') return;
    walk(document.body || document.documentElement);
    if (document.title) document.title = conv(document.title);
    document.documentElement.lang = 'zh-Hans';
    var sw = document.getElementById('langSw');
    if (sw){ sw.textContent = '繁體'; sw.href = '?lang=zh-Hant'; }
  }
  function boot(){
    apply();
    if (mode !== 's') {
      var sw = document.getElementById('langSw');
      if (sw){ sw.textContent = '简体'; sw.href = '?lang=zh-Hans'; }
      return;
    }
    var t = null;
    new MutationObserver(function(){
      clearTimeout(t); t = setTimeout(apply, 120);
    }).observe(document.body, {childList:true, subtree:true, characterData:true});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
</script>
'''
script = SCRIPT.replace('__ZH__', ZH)
h = h.replace('</body>', script + '\n</body>', 1)
open(SRC, 'w', encoding='utf-8').write(h)

# 3) 舊的 zh-hans 連結 → 同頁轉址，避免死鏈
os.makedirs('zh-hans', exist_ok=True)
red = ('<!DOCTYPE html><html lang="zh-Hans"><head><meta charset="utf-8">'
       '<meta http-equiv="refresh" content="0;url=../index.html?lang=zh-Hans">'
       '<link rel="canonical" href="../index.html?lang=zh-Hans">'
       '<title>简体</title></head><body style="background:#0b1020;color:#e9eefc;'
       'font-family:sans-serif;padding:40px">正在切換到简体… '
       '<a style="color:#e8c877" href="../index.html?lang=zh-Hans">繼續</a></body></html>')
open('zh-hans/index.html', 'w', encoding='utf-8').write(red)
print('bilingual ok', len(h))
