# -*- coding: utf-8 -*-
"""把繁體成品改造成單頁雙語：同一個網址、頁首「繁／简」切換鈕、就地切換不換頁。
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

ZH = json.dumps(pairs, ensure_ascii=False, separators=(',', ':'))

SCRIPT = '''
<script>
/* 同頁雙語：頁首「繁／简」切換，就地轉換、不重新載入；記住上次選擇 */
(function(){
  var ZH = __ZH__;
  var KEY = 'voteboard-lang';
  var ATTR = ['alt','title','placeholder','aria-label','content'];
  var SKIP = /^(SCRIPT|STYLE|NOSCRIPT)$/;
  var store = new Map();   /* textNode -> 繁體原文 */
  var aStore = new Map();  /* element  -> {attr: 繁體原文} */
  var tTitle = document.title;
  var mode = 'hant', tm = null;

  function conv(s){ return s.replace(/[\\u4e00-\\u9fa5]/g, function(c){ return ZH[c] || c; }); }

  function convertAll(root){
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false), n, list = [];
    while ((n = w.nextNode())){
      if (!n.nodeValue || !/[\\u4e00-\\u9fa5]/.test(n.nodeValue)) continue;
      if (n.parentNode && SKIP.test(n.parentNode.nodeName)) continue;
      list.push(n);
    }
    list.forEach(function(t){
      if (!store.has(t)) store.set(t, t.nodeValue);
      var o = store.get(t);
      if (t.nodeValue !== conv(o)) t.nodeValue = conv(o);
    });
    (root.querySelectorAll ? root.querySelectorAll('*') : []).forEach(function(el){
      ATTR.forEach(function(a){
        var v = el.getAttribute(a);
        if (!v || !/[\\u4e00-\\u9fa5]/.test(v)) return;
        var m = aStore.get(el) || {};
        if (!(a in m)) m[a] = v;
        aStore.set(el, m);
        el.setAttribute(a, conv(m[a]));
      });
    });
  }

  function restoreAll(){
    store.forEach(function(v, k){ k.nodeValue = v; });
    aStore.forEach(function(m, el){ for (var a in m) el.setAttribute(a, m[a]); });
    store.clear(); aStore.clear();
  }

  function paint(){
    var sw = document.getElementById('langSw');
    if (sw) {
      Array.prototype.forEach.call(sw.querySelectorAll('button'), function(b){
        var on = b.getAttribute('data-lang') === (mode === 'hans' ? 'zh-Hans' : 'zh-Hant');
        b.className = on ? 'on' : '';
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    document.documentElement.lang = (mode === 'hans' ? 'zh-Hans' : 'zh-Hant');
    document.title = (mode === 'hans' ? conv(tTitle) : tTitle);
  }

  function setMode(m, persist){
    mode = m;
    if (m === 'hans') convertAll(document.body || document.documentElement);
    else restoreAll();
    paint();
    if (persist !== false) {
      try { localStorage.setItem(KEY, m); } catch(e){}
      try {
        var u = new URL(location.href);
        u.searchParams.set('lang', m === 'hans' ? 'zh-Hans' : 'zh-Hant');
        history.replaceState(null, '', u.toString());
      } catch(e){}
    }
  }

  var first = null;
  try { first = localStorage.getItem(KEY); } catch(e){}
  if (first !== 'hans' && first !== 'hant') {
    var q = new URLSearchParams(location.search).get('lang');
    if (q) first = /hans|cn|sg/i.test(q) ? 'hans' : 'hant';
    else first = /^zh(-|_)?(cn|sg|hans)/i.test(navigator.language || '') ? 'hans' : 'hant';
  }

  function boot(){
    var sw = document.getElementById('langSw');
    if (sw) sw.addEventListener('click', function(e){
      var b = e.target.closest ? e.target.closest('button') : null;
      if (!b) return;
      setMode(b.getAttribute('data-lang') === 'zh-Hans' ? 'hans' : 'hant');
    });
    setMode(first, false);
    /* 一律監看：不論一開始是繁或简，之後切换或 60 秒資料更新都能跟上 */
    new MutationObserver(function(list){
      if (mode !== 'hans') return;
      list.forEach(function(m){
        if (m.type === 'characterData' && store.has(m.target) && m.target.nodeValue !== conv(store.get(m.target)))
          store.set(m.target, m.target.nodeValue);
      });
      clearTimeout(tm);
      tm = setTimeout(function(){ if (mode === 'hans') convertAll(document.body || document.documentElement); }, 80);
    }).observe(document.body, {childList:true, subtree:true, characterData:true});
    window.addEventListener('load', function(){
      if (mode === 'hans') convertAll(document.body || document.documentElement);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
</script>
'''
script = SCRIPT.replace('__ZH__', ZH)
h = h.replace('</body>', script + '\n</body>', 1)
open(SRC, 'w', encoding='utf-8').write(h)

# 2) 舊的 zh-hans 連結 → 同頁轉址，避免死鏈
os.makedirs('zh-hans', exist_ok=True)
red = ('<!DOCTYPE html><html lang="zh-Hans"><head><meta charset="utf-8">'
       '<meta http-equiv="refresh" content="0;url=../index.html?lang=zh-Hans">'
       '<link rel="canonical" href="../index.html?lang=zh-Hans">'
       '<title>简体</title></head><body style="background:#0b1020;color:#e9eefc;'
       'font-family:sans-serif;padding:40px">正在切換到简体… '
       '<a style="color:#e8c877" href="../index.html?lang=zh-Hans">繼續</a></body></html>')
open('zh-hans/index.html', 'w', encoding='utf-8').write(red)
print('bilingual ok', len(h))
