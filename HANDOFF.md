# 交接：2026 九合一開票匯總平台（v2／動態排序版）

> 更新時間：2026-11-28 13:5x（UTC+8）｜交接碼 338（v1）→ 本版重新 register
> 專案目錄：`/Users/chenhaowei/DoubaoWork/chats/2026-11-28/new-chat-37`

## 目前狀態（一句話）
線上版 https://tmnfjk6m-max.github.io/tw-2026-vote-board/ 已是「動態排序卡片」版：同一縣市內票數高者自動升到第一列，票數更新時有 FLIP 滑動換位動畫；無票數時維持依號次。

## 本版（v1.2.0）做了什麼
- `template.html` 的 `render()` 改為三層：`has`（是否有任何票數）→ 決定 `SORT`（'v' 票數降冪／'no' 號次）→ `paint()` 更新數字 → `flip()` 換位。
- DOM 只建一次（`fillHost()` 建卡、`N[縣市]` 存 box/els/nums），之後只改文字與順序，避免重繪導致動畫失效。
- `flip()` 用 FLIP：記錄舊 `getBoundingClientRect().top`、`appendChild` 重排、補 `translateY` 差再歸零，500ms ease；`prefers-reduced-motion` 時直接換位不補間。
- 數字變動加 `.flash` 金色閃動；票數降冪模式下第一名卡片加 `.lead` 淡金底（僅反映票數，非背書）。
- 工具列加「依號次／依票數」切換（`SORT` 使用者手動選過就 `USER_SORT=true`，不再自動切換）。
- 百分比改以「該縣市已輸入票數總和」為分母。

## 修掉的兩個 bug（重要，勿回退）
1. `render()` 原本先 `paint()` 再切 `SORT`，第一輪仍依號次 → 改成先判 `has` 再 `paint()`。
2. 號次分支誤寫 `a.c.no-b.c.no`（`a` 是候選人不是 `{c,v}`）→ 造成 `Cannot read properties of undefined (reading 'no')` 使整個 `paint()` 中斷 → 已改 `a.no-b.no`。

## 驗證方式（已跑過）
把 `vote_data.json` 放同目錄並以本機 http 服務打開，headless Chrome `--dump-dom` 檢查：
- 81 張 `.cand` 全數渲染；
- 臺北市灌 沈伯洋900／蔣萬安800／郭璽100 後，DOM 順序為 沈→蔣→郭→（其餘依號次）；
- 排序切換鈕狀態切到 `v`、`.lead` 標記 1 張。

## 關鍵路徑與指令
- 改版流程：改 `template.html` → `python3 build.py` → `bash sync_github.sh "訊息"` → `gh release create v1.2.0`
- `sync_github.sh` 會把最新 `交接_2026九合一*` 複製成 repo 的 `HANDOFF.md`
- 倉庫 https://github.com/tmnfjk6m-max/tw-2026-vote-board ｜Pages https://tmnfjk6m-max.github.io/tw-2026-vote-board/
- 資料契約：`S.counties[縣市][姓名]=票數`；localStorage `vote115_state_v1`；60 秒輪詢 `vote_data.json`

## 仍未完成／已知缺口
- 官網「豆有絕活」投稿：卡在缺姓名／手機／豆包工作 UID 三個必填值（封面用 `shots/01-desktop-hero.png`）。
- 抖音圖文第三話題 `#自从我开始用豆包工作` 只落成純文字、未綁真話題。
- 魏造文（基隆市長候選人）仍無肖像（80/81）；花蓮縣選舉人數從缺顯示「—」。
- CEC 即時票數 API 仍無法穩定逆向，資料靠貼 JSON／逐行文字／`vote_data.json`。

## 原則（不可違反）
全程繁體中文；**不得捏造或推估票數**，未取得前一律「—」；卡片順序只反映票數或號次，不做評價背書；肖像誤植可回報下架；每次推版附 repo 與該版 Release 連結。
