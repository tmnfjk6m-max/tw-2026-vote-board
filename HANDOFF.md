# 交接：2026 九合一開票匯總（v7／縣市長＋議員分區）

> 2026-11-28｜目錄 `~/DoubaoWork/chats/2026-11-28/new-chat-42`（源碼自 new-chat-37 接手）

## 線上
- 繁：https://tmnfjk6m-max.github.io/tw-2026-vote-board/
- 簡：https://tmnfjk6m-max.github.io/tw-2026-vote-board/zh-hans/ （0 秒轉址到 `?lang=zh-Hans`，同頁切換）
- 倉庫 https://github.com/tmnfjk6m-max/tw-2026-vote-board

## 本版改動（v7）
1. **新增「議員」獨立區塊**，放在「縣・市」之後、開票資料面板之前；縣市長區塊完全不動。兩區各自有索引 chips 與「全部展開」，互不混合。
2. 議員資料：22 縣市、**221 個選區、1,493 位候選人**，卡片含號次、姓名、政黨、**每人一張中選會候選人登記照**（1493/1493 全數有圖，24MB，長邊 300px、JPEG q70）。
3. 議員卡依「選區」分組（第01選區…依號次排序、候選人依號次排序），縣市卡預設收合，可點開；支援 `#m-臺北市` 錨點自動展開。
4. 票數可匯入：`{"councils":{"臺北市":{"第03選區[區域]":{"許淑華":12345}}}}`，與原本縣市長格式可同時貼；`vote_data.json` 亦支援 `councils` 鍵。
5. 選舉目標區塊補上「本頁已載入 1,493 位議員候選人」，footer 增加肖像來源。

## 資料來源與抓法（重要）
- 名單／號次／選區／肖像：選舉黃頁 `https://elections.olc.tw`
  - 根：直轄市議員 `99c5bedb-7a1e-4cd9-a76a-bd2c4b9daf56`、縣市議員 `aea28ee4-7a4f-4272-974a-1dc2f11cf23f`
  - 樹：`/api/elections/index/<根id>` → 縣市 → 選區
  - 候選人：`/api/elections/candidates/<選區id>`（含 name/party/no/image/gender/birth）
  - 必須帶 `User-Agent`，否則 403；單請求 13–24 秒，**要並行**（10 条线程，221 選區約 8 分鐘）
- 肖像：API 給 `https://elections.olc.tw/img/<path>.jpg` 是 404，**實際要改成 `/media/<path>.jpg`**；下載後 `sips -Z 300 -s formatOptions 70` 壓縮。
- 檔名 `img/mc/<縣市碼>_<選區序>_<號次>.jpg`，全 ASCII（避免簡體轉換破壞路徑）。**雲林縣多名候選人無號次** → 檔名會撞，故用 `mc_map.json`（`縣市|選區|姓名 → 檔名`）定位，重跑請先讀它。

## 指令
```
cd ~/DoubaoWork/chats/2026-11-28/new-chat-42
python3 build_council_data.py   # 由 olc_council.json + mc_map.json 產 data_council.json
python3 build.py                # 注入 DATA（縣市長 + councils）
python3 build_bilingual.py      # 同頁繁簡
bash sync_github.sh "訊息"       # 複製 index.html/img/資料檔到 /tmp/ghpub 並推送
```

## 已知限制／未完成
- **各議員選區的「應選名額」尚未取得**（只有縣市總額 919 席），所以議員卡不做「當選」判定，只顯示票數與得票率；要判定需再抓中選會各選區應選名額。
- 縣市長：魏造文無肖像（80/81）；花蓮縣選舉人數顯示「—」。
- 議員票數目前無自動來源（中選會計票網站無公開 JSON 時），靠手動／vote_data.json 匯入。

## 原則
繁體為主、另出簡體；票數不得捏造；卡片排序只反映票數或號次，非當選門檻、非背書；每版附 repo＋Release。
