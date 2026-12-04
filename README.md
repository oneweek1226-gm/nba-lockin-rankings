# NBA Lock-In 排名與 FA 分析

6 人 Sleeper Lock-In NBA Fantasy 聯盟（League ID `1417917808020361216`，Team `iamgm`）的零成本資料管線與靜態前端。GitHub Actions 每日香港時間 **15:30** 抓取 Sleeper 名單／位置資格與 ESPN 逐場 Box Score，計算單場 FP、最近 20 場 Hit Rate、3.5 場達標機率與近況，輸出 JSON／CSV 給網頁及 Google Sheet。

> 本專案目前是**本機已驗證的完整專案**，尚未代表已部署到你的 GitHub 或 Vercel。部署步驟見下文；所有 2026-12-04 的數字都是當時快照，會隨每日更新改變。

![桌面版：全部球員排名](preview/final-all.png)

![桌面版：球員逐場明細](preview/final-all-detail.png)

![手機版：球員明細彈層](preview/final-mobile-detail2.png)

---

## 1. 功能一覽

- **每日自動更新**：GitHub Actions `30 7 * * *`（UTC）= HKT 15:30；亦可手動觸發或整季回填。
- **精確計分**：PTS、3PM、REB、AST、STL、BLK、TO、TF、FF，加上 DD／TD／40+／50+／15AST／20REB 全部疊加。
- **核心指標**：24+／30+／40+ Hit Rate（最近 20 場）、3.5 場達標機率、L7／L14 平均與最高 FP、L10 平均 MIN、FP/MIN、球權代理指標。
- **快速門檻**：可按近 10 場平均 MIN（≥18／22／26）與 GP（≥5／10／15）篩選；小樣本門檻動態取 `min(15, max(8, 聯盟最高 GP × 0.4))`。
- **Latest Game Watch**：頁面上方折疊顯示最新比賽日 30+ FP 球員，以及 FA／Waivers 的 24+ FP 球員，附 FP、MIN 與 `該場 MIN − L10 Avg MIN`；同時輸出 `data/daily_watch.json`。
- **傷病資料**：可一鍵排除 Injury 狀態非空的球員；展開球員資料可查看 ESPN 傷病簡述，CSV 同步提供 `Injury Detail`。
- **歸屬篩選**：全部、FA／Waivers、Team iamgm、其餘五隊。
- **位置分頁**：ALL／PG／SG／G／SF／PF／F／C／U；多位置球員會在各對應分頁重複出現，並顯示完整位置標籤。
- **搜尋與排序**：姓名搜尋、多維排序、null 值排最後、穩定 tie-break。
- **逐場明細**：桌面 inline 展開、手機底部彈層；最近 10 場日期、對手、結果、MIN、PTS／3PM／REB／AST／STL／BLK／TO、Bonus 拆解、最終 FP 及 Injury Detail，日期可連到 ESPN 比賽頁。
- **狀態列**：最後更新 HKT、League ID、CSV 下載與複製 raw 連結。
- **防呆**：無比賽、個別 API 失敗、欄位缺失、快取損壞都不中斷整批；保留既有資料並寫入日誌。

### 本次本機驗證快照（2026-12-05 00:49 HKT）

| 項目 | 數值 |
|---|---:|
| 聯盟 | `26-27 NBA cup`，season 2026，week 7 |
| 隊伍 | 6 隊；每隊 15 人（14 主名單 + 1 IR）；9 先發 + 5 BN |
| 公開球員 | 485 人（90 名單 + 395 FA） |
| 逐場快取 | 325 場（2026-10-20 至 2026-12-03） |
| ESPN 球員對應 | 490 人，0 未對應 |
| 最新快取賽事 | 2026-12-03（NBA ET 日期） |
| 聯盟最高 GP / 小樣本門檻 | 23 / GP < 9.2（`min(15, max(8, 23 × 0.4))`） |
| 小樣本球員 | 122 人 |
| Latest Game Watch | 8 人 |
| 更新警告 | 0 |

---

## 2. 資料流

```mermaid
flowchart LR
    A[Sleeper API<br/>league / rosters / users / players] --> C[Python 管線]
    B[ESPN scoreboard + summary + injuries<br/>Box Score / play-by-play / injury notes] --> C
    C --> D[data/cache/*.jsonl<br/>逐場快取、缺漏清單]
    C --> E[data/players.json]
    C --> F[data/fantasy_rankings.csv]
    C --> G[data/meta.json]
    C --> W[data/daily_watch.json]
    E --> H[靜態前端<br/>index.html + assets/]
    W --> H
    F --> I[Google Sheets<br/>IMPORTDATA]
    H --> J[GitHub Pages / Vercel]
```

GitHub Actions 只負責「抓取 → 計算 → commit 資料」。前端是純靜態檔案，沒有伺服器、資料庫或 API key；Pages／Vercel 讀取 commit 後的 `data/`。

---

## 3. 計分規則（與 Sleeper league settings 核對）

每場比賽的 FP：

| 項目 | 係數 | 備註 |
|---|---:|---|
| PTS | +0.5 | 每得 1 分 |
| 3PM | +0.5 | 每投進 1 顆三分；連同得分實得 3×0.5 + 0.5 = 2.0 FP |
| REB | +1.0 | 不分 OREB／DREB |
| AST | +1.0 | |
| STL | +2.0 | |
| BLK | +2.0 | |
| TO | -1.0 | |
| TF | -2.0 | 技術犯規 |
| FF | -2.0 | 惡意犯規 |
| DD | +1.0 | PTS／REB／AST／STL／BLK 任兩項 ≥10 |
| TD | +2.0 | 上述任三項 ≥10；與 DD 疊加，共 +3.0 |
| 40+ PTS | +2.0 | 單場 ≥40 分 |
| 50+ PTS | +2.0 | 單場 ≥50 分；與 40+ 疊加，共 +4.0 |
| 15+ AST | +2.0 | |
| 20+ REB | +2.0 | |

**零權重**：FGM、FGA、FG Missed、FTM、FTA、FT Missed、3PA、3P Missed、OREB／DREB 細分、Personal Foul、Plus/Minus。

### 計分範例（Luka Dončić，2026-12-02，LAL @ NOP）

逐場資料：45 PTS、7 3PM、12 REB、11 AST、5 STL、1 BLK、7 TO、1 TF。

```text
得分       45 × 0.5  = 22.5
三分        7 × 0.5  =  3.5
籃板       12 × 1.0  = 12.0
助攻       11 × 1.0  = 11.0
抄截        5 × 2.0  = 10.0
阻攻        1 × 2.0  =  2.0
失誤        7 × -1.0 = -7.0
技術犯規    1 × -2.0 = -2.0
DD          +1.0
TD          +2.0
40+         +2.0
────────────────────────
最終 FP              = 57.0
```

此場已在 `data/players.json` 的逐場明細中核對為 `fp: 57.0`，Bonus 為 `dd: 1.0, td: 2.0, b40: 2.0`。

---

## 4. 指標定義

| 指標 | 定義 |
|---|---|
| GP | 有上場時間 `MIN > 0` 的逐場紀錄數；DNP／0 分鐘不計入 GP、Hit Rate 或平均 |
| Sample | `min(GP, 20)`，即最近 20 場實際出賽樣本 |
| Hit 24% / 30% / 40% | 樣本中 `FP >= 24 / 30 / 40` 的場次比例 |
| 小樣本 | `GP < min(15, max(8, 聯盟最高 GP × 0.4))`；前端顯示 badge，可用「隱藏小樣本」過濾 |
| Min AVG MIN / Min GP | 以前端欄位 `avg_min`（近 10 場場均分鐘）及 `gp` 套用所選下限 |
| Latest Game Watch | 最新日期逐場紀錄中，所有 FP ≥30 球員及 FA／Waivers 且 FP ≥24 球員；MIN Δ = 該場 MIN − `avg_min` |
| 3.5G 30+ / 40+ Prob | `1 - (1 - hit_rate) ^ 3.5`；以百分比顯示；無樣本顯示 `—` |
| L7 / L14 平均 FP | 以 ET 比賽日期計的日曆窗口：`[reference - (N-1) 天, reference]` |
| L7 / L14 最高 FP | 同一日曆窗口內最高單場 FP |
| 場均 MIN（L10） | 最近 10 場實際出賽的平均上場分鐘 |
| FP/MIN（L10） | 最近 10 場總 FP ÷ 最近 10 場總分鐘；等同 L10 場均 FP ÷ L10 場均 MIN，四捨五入至 3 位；無分鐘資料時為空值 |
| 球權代理指標（L10） | `FGA + 0.44 × FTA + TO + AST` 的最近 10 場平均；**不是**官方 USG% |
| 本季平均 / 單場最高 | 所有實際出賽的平均 FP／最高 FP |
| 預設排名 | Hit30 降序 → Hit40 降序 → L14 平均 FP 降序 → 姓名 |

`reference` 取 `max(今日 ET, 快取中最新比賽日)`。這樣在沒有新比賽的日子，L7／L14 仍會隨日曆向前滾動；不是「最近 7／14 場」。

> 3.5 場機率是規劃參考，不是保證。它假設每場獨立且命中率不變；真實比賽有背靠背、傷病、對手強度與輪休等相關性。

---

## 5. 專案結構

```text
nba-lockin/
├─ .github/workflows/update_rankings.yml   # 每日 HKT 15:30 更新
├─ assets/
│  ├─ app.js                               # 資料載入、篩選、排序、明細、modal
│  ├─ styles.css                           # 深色高密度主題與響應式版面
│  └─ favicon.svg
├─ config/
│  ├─ player_aliases.json                  # ESPN 姓名 → Sleeper ID 手動覆寫
│  └─ manual_fouls.json                    # TF/FF 手動覆寫（完整數量）
├─ data/
│  ├─ players.json                         # 前端主要資料（含 last10）
│  ├─ fantasy_rankings.csv                 # Google Sheets IMPORTDATA
│  ├─ daily_watch.json                      # 最新賽事達標球員觀察榜
│  ├─ meta.json                            # 聯盟、更新時間、警告、快取統計
│  └─ cache/
│     ├─ games_2026.jsonl                  # append-only 逐場快取
│     ├─ sleeper_snapshot.json             # Sleeper 失敗時回補
│     ├─ missing_2026.json                 # 待重試 Box Score
│     └─ unmatched_players.json            # 未對應 ESPN 球員
├─ scripts/
│  ├─ config.py                            # 常數、SCORING、隊名映射
│  ├─ http.py                              # requests session + retry
│  ├─ scoring.py                           # FP、Hit Rate、3.5 場機率
│  ├─ sleeper.py                           # Sleeper 抓取、snapshot、名單格位
│  ├─ espn.py                              # scoreboard、summary、傷病資料、TF/FF 解析
│  ├─ cache.py                             # JSONL 快取、原子寫入
│  ├─ names.py                             # 姓名正規化
│  ├─ transform.py                         # 球員映射、滾動指標、排名、輸出
│  └─ update_data.py                       # 主流程與防呆
├─ tests/test_scoring.py                   # 計分、機率、姓名、位置、DNP 測試
├─ index.html
├─ requirements.txt
├─ .nojekyll                               # GitHub Pages 不跑 Jekyll
└─ README.md
```

`preview/` 是版面驗證截圖，不是執行必需品。

---

## 6. 本機執行

需求：Python 3.12（3.10+ 應可，但以 3.12 驗證）、網絡連線。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m unittest discover -s tests -v

# 首次：整季回填（會抓 2026-10-20 起所有已結束比賽）
python -m scripts.update_data --full-backfill

# 之後：只刷新最近窗口
python -m scripts.update_data
```

啟動前端（必須用 HTTP，不可直接開 `file://`，否則 `fetch` 會被瀏覽器阻擋）：

```bash
python -m http.server 8000
# 瀏覽 http://127.0.0.1:8000/
```

常用參數：

```bash
python -m scripts.update_data --days 3       # 只刷新最近 3 個 ET 日期
python -m scripts.update_data --skip-fetch   # 不抓賽程/Box Score，只用快取重建輸出
python -m scripts.update_data --max-workers 8
```

`--skip-fetch` 仍會抓 Sleeper 名單；若 Sleeper 失敗且已有 snapshot，會用 snapshot 回補。完全離線且沒有 snapshot 時，程式會回傳非零並保留既有輸出。

---

## 7. 部署到 GitHub Pages

1. 在 GitHub 建立**公開** repo（Google Sheets `IMPORTDATA` 需要公開 raw；私人 repo 的 raw 需要 token，IMPORTDATA 不支援）。
2. 將本專案 push 到 `main`：

   ```bash
   git init
   git add .
   git commit -m "feat: NBA Lock-In rankings pipeline"
   git branch -M main
   git remote add origin https://github.com/<你的帳號>/<repo>.git
   git push -u origin main
   ```

3. 到 repo **Settings → Actions → General → Workflow permissions**，選 **Read and write permissions**，儲存。workflow 已宣告 `permissions: contents: write`，但 repo 層級若封鎖寫入仍會失敗。
4. 到 **Actions → Update NBA Lock-In rankings → Run workflow**，第一次可勾選 `full_backfill`，確認資料成功 commit。
5. 到 **Settings → Pages → Build and deployment**：
   - Source：**Deploy from a branch**
   - Branch：`main`
   - Folder：`/ (root)`
   - Save
6. 幾分鐘後開啟 `https://<你的帳號>.github.io/<repo>/`。

> GitHub Actions 的 cron 是 UTC，`30 7 * * *` 對應 HKT 15:30。GitHub 可能在繁忙時段延遲數分鐘至數十分鐘；它不是硬性即時排程。若 15:30 必須非常準時，應改用 VPS／Cloudflare Worker 等外部排程。

### 部署到 Vercel

1. Vercel → **Add New → Project** → 匯入同一個 GitHub repo。
2. Framework Preset：**Other**；Root Directory：`.`；Build Command 留空；Output Directory：`.`。
3. Deploy。因為資料已 commit，Vercel 會把 `index.html`、`assets/`、`data/` 當靜態檔案提供。
4. GitHub Actions 每次 commit `data/` 後，Vercel 會自動重新部署。

Vercel 不需要執行 Python；Python 只在 GitHub Actions 或本機跑。若你想用 Vercel Cron 取代 GitHub Actions，需另寫 serverless 函式並處理資料 commit／持久化，本專案未包含此路線。

---

## 8. Google Sheet `IMPORTDATA`

在 Google Sheet 的 A1 貼上（把 `<帳號>`、`<repo>` 換成實際值；分支不是 `main` 時一併改）：

```gs
=IMPORTDATA("https://raw.githubusercontent.com/<帳號>/<repo>/main/data/fantasy_rankings.csv")
```

CSV 是 UTF-8、25 欄，第一列是標題。若只想看有足夠樣本的球員，可在另一個工作表用 `QUERY`：

```gs
=QUERY(
  IMPORTDATA("https://raw.githubusercontent.com/<帳號>/<repo>/main/data/fantasy_rankings.csv"),
  "select Col2, Col10, Col15, Col17, Col21, Col22 where Col10 >= 10 order by Col17 desc",
  1
)
```

欄位對應：A Rank、B Player、C NBA Team、D Positions、E Status、F Injury、G Injury Detail、H Fantasy Team、I Slot、J GP、K Sample (L20)、L Avg FP、M L7 Avg FP、N L14 Avg FP、O Max FP、P Hit 24%、Q Hit 30%、R Hit 40%、S 3.5G 30+ Prob %、T 3.5G 40+ Prob %、U Avg MIN (L10)、V FP/MIN (L10)、W Usage Proxy (L10)、X Last Game、Y Sleeper ID、Z ESPN ID、AA Updated (HKT)。上例的 `GP >= 10` 是示範用戶自行選擇的下限；動態小樣本門檻請參考 `data/meta.json` 的 `window.small_sample_threshold`（每次資料更新可能改變）。

注意事項：

- Google Sheets 對 `IMPORTDATA` 有快取與重算頻率限制；資料已更新但表格未變時，可到 **File → Settings → Calculation → Recalculate**，或重新開啟檔案。
- repo 必須公開；`raw.githubusercontent.com` 不接受 Google 的登入 token。
- `IMPORTDATA` 只讀 CSV，不會寫回；所有篩選、排序請在 Google Sheet 端用 `QUERY`／樞紐分析表處理。
- CSV 的 `Updated (HKT)` 欄可用来判斷資料新鮮度。

---

## 9. 每日流程與防呆

`python -m scripts.update_data` 的順序：

1. 抓 Sleeper league／rosters／users／players；任何一項失敗時，用 `data/cache/sleeper_snapshot.json` 回補，並把警告寫入 `meta.json`。
2. 驗證聯盟隊數、名單格位與計分設定；不一致只警告，不中斷。
3. 載入 `games_2026.jsonl`；決定抓取窗口：
   - 沒有快取或 `--full-backfill`：從 `season_start_date` 開始。
   - `--days N`：最近 N 個 ET 日期。
   - 平常：最新快取日 − 2 天，並重試 `missing_2026.json` 的日期。
4. 抓 ESPN scoreboard，只處理 `completed` 賽事；逐場 summary 用 thread pool 抓取。
5. 新比賽 append 到 JSONL；最後兩天即使已快取也會重抓，吸收 stat correction。
6. 個別 Box Score 失敗：寫入 `missing_2026.json`，下次自動重試；不影響其他比賽。
7. 以 Sleeper player ID 對應 ESPN 球員；姓名正規化、alias 覆寫、未對應清單。
8. 排除 0 分鐘 DNP，計算逐場 FP、滾動指標、排名。
9. 原子寫入 `players.json`、`meta.json`、`daily_watch.json`、`fantasy_rankings.csv`；最後寫 `unmatched_players.json`。

防呆行為：

| 情境 | 行為 |
|---|---|
| 當日沒有 NBA 比賽 | scoreboard 為空；仍用快取重建，不中斷 |
| 完全沒有快取／沒有比賽 | 回傳 1，**不覆寫**既有輸出 |
| 個別 summary 抓取失敗 | 記錄 missing，保留舊快取，下一輪重試 |
| 個別欄位缺失 | 以 0 或缺省值處理，該場仍可計分；日誌保留 |
| Sleeper API 失敗 | 用 snapshot；沒有 snapshot 才回傳 1 |
| JSONL 有壞行 | 跳過壞行並 warning，其餘照常 |
| 計算後沒有球員 | 回傳 1，不覆寫既有輸出 |
| 寫入中途失敗 | 先寫 `.tmp` 再 `os.replace`，避免半截檔案 |

日誌：`logs/update.log`（每次執行覆寫）；GitHub Actions 另上傳為 artifact，保留 14 天。

---

## 10. 維護與手動修正

### 10.1 ESPN 姓名對不上

先看 `data/cache/unmatched_players.json`。在 `config/player_aliases.json` 加入：

```json
{
  "aliases": {
    "Some Player": "<Sleeper player_id>",
    "Another Player|LAL": "<Sleeper player_id>"
  }
}
```

- 鍵可以是正規化姓名，或 `姓名|NBA 隊縮寫`；後者用於同名球員。
- 值必須是 Sleeper `player_id`（字串）。
- 改完後執行 `python -m scripts.update_data --skip-fetch` 重建。

### 10.2 TF／FF 需要人工核對

ESPN 公開 Box Score 沒有可靠的球員 TF／FF 欄位，本專案從 play-by-play 文字解析。個人技術犯規、翻球、雙技術、惡意犯規會計入；防守三秒、教練技術犯規、團隊技術犯規不計入。若你核對官方 play-by-play 後發現差異，可在 `config/manual_fouls.json` 覆寫：

```json
{
  "games": {
    "<ESPN event id>": {
      "<ESPN athlete id 或 ESPN 姓名>": {
        "tf": 1,
        "ff": 0
      }
    }
  }
}
```

值是**該場完整數量**，不是增量；`0` 代表清零。改完後執行 `--skip-fetch`，程式會重算該場 FP、Bonus 與所有滾動指標。

### 10.3 快取與回填

- `data/cache/games_2026.jsonl` 是 append-only；重抓同一個 game id 會 append 新行，載入時以最後一行為準。
- 重複行超過 30 行時，`maybe_compact()` 會自動重寫成每個 game id 一行。
- 要整季重抓：`python -m scripts.update_data --full-backfill`。
- 要清空重來：刪除 `data/cache/games_2026.jsonl`、`missing_2026.json` 後跑 `--full-backfill`；輸出檔會在成功後才覆寫。

---

## 11. 資料來源與查閱日期

以下端點在 **2026-12-04（HKT）** 由本專案實際請求並驗證；它們都是非官方公開端點，沒有 SLA，隨時可能改版或封鎖。

| 用途 | 端點 |
|---|---|
| Sleeper 聯盟 | `https://api.sleeper.app/v1/league/1417917808020361216` |
| Sleeper 名單 | `https://api.sleeper.app/v1/league/1417917808020361216/rosters` |
| Sleeper 使用者 | `https://api.sleeper.app/v1/league/1417917808020361216/users` |
| Sleeper NBA 球員 | `https://api.sleeper.app/v1/players/nba` |
| ESPN 賽程 | `https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=YYYYMMDD` |
| ESPN 單場摘要 | `https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={event_id}` |
| 球員頭像 | `https://sleepercdn.com/content/nba/players/{player_id}.jpg` |

Sleeper 端點回傳的聯盟設定（查閱日 2026-12-04）：6 隊、`league_average_match=1`（League Median 開啟）、`reserve_slots=1`、`roster_positions` 為 PG/SG/G/SF/PF/F/C/UTIL/UTIL + 5 BN、`scoring_settings` 與上文計分表一致、week 7。

ESPN 的 team abbreviation 與 Sleeper 不完全相同；程式已映射 `GS→GSW`、`NO→NOP`、`NY→NYK`、`SA→SAS`、`UTAH→UTA`、`WSH→WAS`。

---

## 12. 資料格式

### `data/players.json`

```json
{
  "schema_version": 1,
  "generated_at_utc": "2026-12-04T08:05:41+00:00",
  "season": "2026",
  "players": [
    {
      "id": "2577",
      "name": "Victor Wembanyama",
      "team": "SAS",
      "positions": ["C"],
      "tabs": ["C", "U"],
      "roster": {"team_id": 2, "team_name": "SkyTree1202", "slot": "C"},
      "gp": 21,
      "sample": 20,
      "hit24": 1.0,
      "hit30": 0.85,
      "hit40": 0.6,
      "prob30": 0.9987,
      "prob40": 0.9595,
      "small_sample": false,
      "last7": {"games": 2, "avg_fp": 47.5, "max_fp": 53.5, "avg_min": 33.0},
      "last10": [
        {
          "game_id": "401910088",
          "date": "2026-12-02",
          "opp": "TOR",
          "min": 35.0,
          "pts": 34,
          "tpm": 3,
          "reb": 11,
          "ast": 5,
          "stl": 2,
          "blk": 2,
          "to": 2,
          "tf": 0,
          "ff": 0,
          "bonus": {"dd": 1.0, "td": 0.0, "b40": 0.0},
          "fp": 41.5
        }
      ]
    }
  ]
}
```

實際欄位比上面更多（`espn_id`、`team_name`、`position_label`、`status`、`injury_status`、`headshot`、`season_avg_fp`、`max_fp`、`usage_proxy`、`trend`、`rank` 等）。`last10` 已按日期新到舊排序。

### `data/meta.json`

包含 `league`、`teams`、`counts`、`window`、`scoring`、`data_sources`、`cache`、`latest_game_date`、`warnings`、`generated_at_hkt`。前端頂部狀態列與資料警告都讀這個檔。

### `data/fantasy_rankings.csv`

27 欄，UTF-8，第一列標題；含 `Injury Detail`、`FP/MIN (L10)`，適合 `IMPORTDATA` 或 Excel。`Updated (HKT)` 每次更新都會變。JSON 與 CSV 不改變既有計分公式。

---

## 13. 已知限制與待核實事項

- **ESPN 非官方**：端點與欄位可能改版；本專案用快取與缺失重試降低影響，但無法保證長期穩定。若 ESPN 大改版，需更新 `scripts/espn.py`。
- **TF／FF 解析不是官方 Box Score**：以 play-by-play 文字為準，可能與 NBA 官方紀錄有出入；請用 `manual_fouls.json` 核對修正。這是目前最大的計分不確定性。
- **Sleeper 名單／傷病有延遲**：`status`、`injury_status`、位置資格以 Sleeper API 當時回傳為準；Waiver 結算、交易、聯盟設定變更後，需等下一次更新。
- **每週 Lock-In／League Median 沒有模擬**：本專案提供逐場 FP 與球員層級指標，不計算每週最佳鎖分陣容、對手比分、Median 排名或季後賽種子。若要加，需另寫 lineup optimizer。
- **Hit Rate 是最近 20 場實際出賽**：已排除 0 分鐘 DNP；這是一個明確假設。若你想把 DNP 當 0 FP 懲罰，需改 `scripts/transform.py` 的 `build_game_logs`。
- **3.5 場機率不是保證**：獨立事件假設，未考慮背靠背、輪休、傷病、對手防守與分鐘波動。
- **L7／L14 是日曆窗口**：不是最近 7／14 場；沒有比賽的日子會讓舊比賽移出窗口。
- **`usage_proxy` 不是官方 USG%**：只是 `FGA + 0.44 FTA + TO + AST` 的 L10 平均，用於排序參考。
- **未部署**：README 提供 GitHub Pages／Vercel 步驟，但本專案沒有你的 GitHub 帳號、repo 或 Vercel 專案，不能聲稱已上線。
- **GitHub Actions 排程可能延遲**：cron 是 best-effort；HKT 15:30 不是硬性保證。
- **公開 repo 需求**：Google Sheets `IMPORTDATA` 無法讀私人 repo 的 raw；若要私人 repo，需改用其他發佈方式。
- **資料快照日期**：本文所有數字為 2026-12-04 HKT 的本機快照；之後的比賽、名單與傷病會改變數字。

---

## 14. 授權與聲明

本專案只供私人 fantasy 聯盟分析，不使用 NBA 官方商標或付費資料。Sleeper、ESPN、NBA 的資料與商標屬各自權利人；請遵守其使用條款，不要高頻抓取。`data/` 是公開統計資料的衍生整理，不包含付費內容。
