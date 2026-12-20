# 阿傑的世界｜低價機票雷達

監控台中（RMQ）、桃園（TPE）、高雄（KHH）出發直飛亞洲的來回機票，只列出低於「平常低價」九折的價格。

## 檔案
- `index.html`：網頁（直接雙擊開啟即可）
- `fetch_deals.py`：抓價、算平常低價／折數／搶票熱度，輸出到 `data/`
- `data/deals.js`、`data/deals.json`：目前達標低價

## 先看示範
```powershell
python fetch_deals.py --demo
```
然後雙擊 `index.html`。

## 換成真實價格
1. 到 https://www.travelpayouts.com/ 免費註冊，取得 API token。
2. 執行：
```powershell
$env:TP_TOKEN = "你的token"; python fetch_deals.py
```
3. 「平常低價」需要累積樣本（每條航線至少 15 筆觀察值），所以前幾輪可能沒有低價上榜，跑幾天後就會越來越準。

## 台中航線：SerpApi（Google Flights）
Travelpayouts 幾乎沒有台中航線資料，所以台中另外用 SerpApi 查 Google Flights。
1. 到 https://serpapi.com/ 註冊，在 Dashboard 複製 API key。
2. 和 Travelpayouts 一起跑：
```powershell
$env:TP_TOKEN = "你的token"; $env:SERPAPI_KEY = "你的key"; python fetch_deals.py
```
- 每次搜尋 = 一條航線 × 一組日期（週五出發、週一回）。11 條航線 × 4 個週末 = 44 組。
- 預設每天最多查 3 次（免費額度約 100 次/月），所以大約兩週輪完一遍。付費方案可設 `$env:SERPAPI_DAILY = "30"` 加快。
- 上榜條件：比 Google 的「一般價格區間」下限還便宜（標示「低於行情」，九折以下則照一般分級）。
- 查過的結果存在 `data/serp_cache.json`，10 天後重查。

## 每 30 分鐘自動更新（Windows 工作排程器）
```powershell
$a = New-ScheduledTaskAction -Execute "python" -Argument "fetch_deals.py" -WorkingDirectory "$PWD"
$t = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName "AjieWorldFlights" -Action $a -Trigger $t
```
（token 要設成使用者環境變數：`[Environment]::SetEnvironmentVariable("TP_TOKEN","你的token","User")`）

## 調整航線
修改 `fetch_deals.py` 最上面的 `ROUTES`。台中的航點請依實際有開的直飛航班增減。
