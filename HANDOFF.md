# 交接：2026 九合一開票匯總（v10｜同頁繁簡切換鈕）

## 本輪新增
- 頁首加「繁／简」分段切換鈕（`#langSw`，`.langsw` 樣式），位置在右上狀態區，與「官方計票 ↗」同排。
- 切換改為**就地轉換、不重新載入**：`build_bilingual.py` 內嵌字表＋原文快取（`store`／`aStore`），
  簡→繁走還原原文，避免「臺→台」這類反向一对多失真。
- 選擇記在 `localStorage['voteboard-lang']`，並以 `history.replaceState` 同步 `?lang=zh-Hans`／`?lang=zh-Hant`，
  分享連結仍可直接指定語言。
- 60 秒自動更新的票數／新插入節點，用 MutationObserver 補轉換（含 characterData 防迴圈判斷）。
- `zh-hans/index.html` 保留為舊連結轉址（`../index.html?lang=zh-Hans`）。

## 現況（回答「是不是共用同一個網址」）
- 是。只有一個網址：https://tmnfjk6m-max.github.io/tw-2026-vote-board/
  繁、簡是同一份 HTML 就地轉字，`zh-hans/` 只是轉址殼。

## 待做
- 16:00 後實測中選會真正票數端點，補進 `try_cec()` 的網址清單。
- 45 位議員名稱對不上（戴瑋姍、忠仁．達祿斯等），加名稱正規化或別名表。
- 若要 <1 分鐘延遲，需自架即時資料桶（Cloudflare Worker／KV），Pages CDN 目前約 1–3 分鐘。

## 位置
- 原始碼 `/Users/chenhaowei/DoubaoWork/chats/2026-11-28/new-chat-42`
- 發布 `/tmp/ghpub` → repo `tmnfjk6m-max/tw-2026-vote-board`
- 一鍵重建＋推送：`bash sync_github.sh "訊息"`
- 停止更新：`pkill -f live_update.sh`；日誌 `/tmp/live_update.log`、`/tmp/collect.log`
