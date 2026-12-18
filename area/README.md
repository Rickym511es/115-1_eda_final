# Area：AIG 面積最佳化

## 給負責串接流程的組員

**這 15 題的第一輪起點只讀 [truth_study/starts/](truth_study/starts/)。請勿呼叫舊 AIG 產生器，也不要混入舊起點。**

1. 從 repo 根目錄讀取 `area/truth_study/starts/<bench>/*.aig`。每題把該資料夾的 **6 或 7 個檔案全部**交給第一輪。例如 ex273 應載入 L25、28、30、32、37、48 共 6 個深度。
2. 若從 [manifest.csv](truth_study/starts/manifest.csv) 讀取，按 `bench` 篩選，再用 **清單所在目錄**拼接 `aig` 欄。不要載入 `seed` 欄，該欄只記錄來源。保留 `pareto=0` 的探索用起點，避免在搜尋前就丟掉不同結構。
3. 若缺檔、雜湊不符或題號不支援，請回報錯誤，避免自動回退。現有流程入口尚未改接這一批檔案。串接時請明確傳入每題目錄，以下方 `--input-dir` 範例為準。

| 請勿當成第一輪輸入 | 原因 |
|---|---|
| `src/gen_initial.py`、`--from-truth`、`out/*/<bench>/pareto/` | 舊的初始合成路徑與舊產物 |
| `area/data/github_in/`、舊版 `round1/inputs/`、`archive/`、`structural_roots/v1/` | 舊交接檔、舊執行結果或封存快照 |
| `truth_study/aig/`、`tools/structure_screen.py`、`--structural-roots` | 第一階段母圖或其入口，未包含完整多深度集合 |
| `run_area_round.py prepare`、`run_compare.py prepare`、`run_flow.py` 的預設準備步驟 | 可能讀取舊輸入或重建母圖，請由串接端跳過舊的起點準備步驟 |

這批共 **92 個 AIG**。15 題各自選一張由真值表模型建立的母圖，同一套 [depths.py](truth_study/depths.py) 對每張圖執行相同重寫與篩選。交接檔已逐列模擬驗證，後續 Area 搜尋仍使用 Berkeley ABC。各題深度、重建及查驗指令見 [多深度起點說明](truth_study/README.md#多深度起點)。

```sh
# 在 repo 根目錄檢查整套交接檔，不會產生或覆寫起點
python3 area/truth_study/check_starts.py
```

舊版 v10（`curve.py` 流程）整包移到 [v10/](v10/README.md)，只作參考。

## 目錄

| 位置 | 內容 |
|---|---|
| `online.py` | Area 搜尋本體：每一步挑一個（AIG, action, seed）交給 ABC，結果通過 CEC 後加入 archive |
| `library.py` | 13 個 action（由 9 個 ABC 指令組成）、品質函數 Q、資料位置 |
| `pool/` | kNN 的訓練資料（`snapshots.csv`、`S2.csv`、`S3.csv`）與 100 題的 train／validation／test 分組（`split.csv`），已在 git 裡，不用重新訓練 |
| [truth_study/](truth_study/README.md) | 逐題推導、母圖、共用的多深度生成與驗證程式 |
| [tools/structure_screen.py](tools/structure_screen.py) | 舊的單階段入口，僅供重現母圖，請勿用於本次交接 |
| `tools/run_area_round.py` | 舊的單輪實驗入口，prepare 不會讀取這次的多深度集合 |
| `tools/run_compare.py` | 先前的排程器比較實驗，prepare 未改接多深度集合 |
| `tools/area_round_report.py`、`tools/animate_area_round.py` | 結果表、圖與逐步播放的動畫 |
| `tools/run_flow.py` | 舊的多輪串接範例，尚未接入這次的多深度集合 |

## 需要什麼

所有指令從專案根目錄執行。單獨生成 15 題起點只需 Python 3.10 以上的標準函式庫。執行完整搜尋請在 **WSL** 使用專案固定版本的 Berkeley ABC `ff1075f9`。預設執行檔是 `/opt/abc-ff1075f9/abc`，同一目錄需有 `abc.rc`；若 ABC 在其他位置，把環境變數 `ABC` 設為該執行檔的絕對路徑。所有實驗都用這一版 ABC，不要換成較新的 upstream。

## 只跑 Area 一輪

以下示範直接執行 Area，使用 v2b：kNN 排程（`k=5`）、以本輪實際收益修正預測（`--memory`）、不加固定成本（`--overhead 0`）、40% 的 worker 時間保留給最淺層面積最小的起點（`--root-quota 0.4 --root-smallest`）。預設 2 個 worker、一輪 3600 秒；沒有可做的動作時（都試過，或放不進剩餘時間）提早結束。

```sh
python3 area/online.py --bench ex276 --input-dir area/truth_study/starts/ex276 --out runs/ex276_area \
  --scheduler knn --k 5 --memory --overhead 0 --root-quota 0.4 --root-smallest
```

結果在 `runs/ex276_area/front.csv`（每列一個通過 CEC 的 AIG，`L` 深度、`A` AND 數），全部結果在 `nodes.csv`，每個動作在 `actions.csv`。

**重複的 AIG。** 起點與搜尋結果都用 AIG 本體判斷是否重複：只比對檔頭、輸出與 AND 段。ABC 寫檔時會把時間寫進註解，比對整個檔案會漏掉同一個 AIG 的副本。A/L 相同但結構不同的 AIG 會保留。

## 先前實驗的本機資料（不作為本次輸入）

`.gitignore` 排除 `area/data/`、`area/docs/`、`area/charts/` 與 `area/v10/` 的資料和文件。`pool/` 由 `tools/export_pool.py` 從本機的 `area/data/redo/stages/` 匯出，路徑欄位改成相對路徑；`online.py` 只讀其中的數值欄位。

| 位置 | 用途 |
|---|---|
| `area/data/github_in/<bench>/` | 舊實驗起點，組員的 `out/*/pareto` 與當時的 `delay_output_aig/` |
| `area/data/pipeline/roots/<bench>/` | 85 題 train／validation 的起點 |
| `area/data/redo/` | 訓練與各階段實驗的原始結果 |
| `area/docs/` | 策略文件 `area_strategy.pdf`、實驗紀錄 `strategy_check.pdf`、結果整理 `area_results.pdf` |
