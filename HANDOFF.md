# 交接：2026 九合一開票匯總（v4／新聞牆＋當選標記）

> 2026-11-28｜交接碼見 register 回報｜目錄 `~/DoubaoWork/chats/2026-11-28/new-chat-37`

## 線上
- 繁：https://tmnfjk6m-max.github.io/tw-2026-vote-board/
- 簡：https://tmnfjk6m-max.github.io/tw-2026-vote-board/zh-hans/
- 倉庫 https://github.com/tmnfjk6m-max/tw-2026-vote-board ｜Release v1.3.0

## 本版改動
1. 新增「選舉目標」區塊：縣市長 22 席（每縣市 1 人、最高票）、議員 919 席（直轄 381＋縣市 538、複數選區取前 N）、村里長 7,780 席（每里 1 人）、公投 1 案（單一結果）；另註鄉鎮市長及區長 204、代表 2,126。
2. 22 縣市議員應選名額表（合計 919，已核對算術）。議員候選人數各縣市未取得可靠來源，僅註明「依中選會名單公告」——不填假數。
3. 標題「全國性公民投票」→「公民投票」（對大陸讀者友善）。
4. 簡體版 `zh-hans/index.html`，用 `zhconv` 轉換；header 有繁↔簡切換鈕。

## 簡體版產生的坑（勿踩）
- 圖片檔名含中文字（如 `img/臺北_2_林志成.jpg`），直接全文轉換會把 臺→台 弄壞路徑 → 必須先把 `img/*.jpg` 與 `vote_data.json` 乙太佔位保護，轉完再還原，並加 `../` 前綴（簡版在子目錄）。
- 屬性值若為路徑類（http、.html、./）不轉，其餘（如 data-*、aria）照轉。

## 指令
- 繁：`python3 build.py` → `bash sync_github.sh "訊息"`（會自動帶上 zh-hans 與 HANDOFF.md）
- 簡：改完繁版後重跑 zhconv 產 `zh-hans/index.html`（腳本邏輯見上，勿只改其中一版）
- 升版：`gh release create vX.Y.Z --title ... --notes ...`

## 仍未完成
- 官網「豆有絕活」投稿缺姓名／手機／豆包工作 UID。
- 抖音第三話題 `#自从我开始用豆包工作` 未綁真話題。
- 魏造文無肖像（80/81）；花蓮縣選舉人數「—」。
- 各縣市議員「候選人數」無可靠來源。

## 原則
繁體為主、另出簡體；票數不得捏造；卡片排序只反映票數或號次，非當選門檻、非背書；每版附 repo＋Release。

## v4 追加（2026-11-28 晚）
- 新增「最新消息」新聞牆（在六都之前），讀 `news_data.json`（60 秒輪詢）；格式 `{"items":[{"t":"21:40","county":"臺北市","name":"蔣萬安","type":"win","text":"...","src":"https://..."}]}`，type 可為 `win`／`concede`。
- 被標 `win` 的候選人：卡片 `box-shadow` 金框、頭像金環、姓名後加「👑 宣布當選」；`concede` 加「宣布敗選」灰標。
- 頁面明示：自行宣布≠中選會公告，只轉述並附原始連結，不代為判定。
- 實測：灌入 2 筆測試宣佈後，DOM 出現 1 張 `cand won`、新聞列表 2 列含來源連結。
- 簡體版改由 `build_hans.py` 產生（新增保護 `news_data.json`），勿手改 `zh-hans/index.html`。
