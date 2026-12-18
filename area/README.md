# Area：AIG 面積最佳化

## 給負責串接流程的組員

**這 15 題的第一輪起點只讀 [truth_study/starts/](truth_study/starts/)。請勿呼叫舊 AIG 產生器，也不要混入舊起點。**

1. 從 repo 根目錄讀取 `area/truth_study/starts/<bench>/*.aig`。每題把該資料夾的 **6 或 7 個檔案全部**交給第一輪。例如 ex273 應載入 L25、28、30、32、37、48 共 6 個深度。
2. 若從 [manifest.csv](truth_study/starts/manifest.csv) 讀取，按 `bench` 篩選，再用 **清單所在目錄**拼接 `aig` 欄。不要載入 `seed` 欄，該欄只記錄來源。保留 `pareto=0` 的探索用起點，避免在搜尋前就丟掉不同結構。
3. 直接執行 `area/online.py` 時，這 15 題預設就會讀取對應的多深度起點，並核對清單、雜湊、真值表與 A/L。第一輪也可以明確指定下方的 `--input-dir`。若驗證失敗請停止，不要回退到舊版輸入。
4. 下一輪若要換成上游交來的電路，使用 `--input-dir <新目錄>`，每個目錄只放同一題的 AIG。此時不要加 `--structural-roots`，避免追加第一輪的起點。

**請勿混用** `src/gen_initial.py`、`out/*/<bench>/pareto/`、`area/data/github_in/`、舊的 `round1/inputs/` 或封存快照。`area/truth_study/aig/` 中的 21 個檔案是重建用母圖。分支 `area` 的 `area/archive/` 保留舊版本，正式模組不依賴其中任何檔案。

這批共 **92 個 AIG**。15 題各自選一張由真值表模型建立的母圖，同一套 [depths.py](truth_study/depths.py) 對每張圖執行相同重寫與篩選。交接檔已逐列模擬驗證，後續 Area 搜尋仍使用 Berkeley ABC。各題深度、重建及查驗指令見 [多深度起點說明](truth_study/README.md#多深度起點)。

```sh
# 在 repo 根目錄檢查整套交接檔，不會產生或覆寫起點
python3 area/truth_study/check_starts.py
```

## 模組與資料

| 位置 | 串接用途 |
|---|---|
| [online.py](online.py) | 每次處理一題，輸出該輪的面積與深度前緣 |
| [library.py](library.py) | ABC 指令、面積與深度量測、等價檢查及品質函數 |
| [structural_inputs.py](structural_inputs.py) | 載入起點清單，檢查各檔案 |
| [pool/](pool/) | 已訓練的 kNN 資料，含 `snapshots.csv`、`S2.csv`、`S3.csv` 與分組表 `split.csv`，無須重新訓練 |
| [truth_study/](truth_study/README.md) | 15 題模型、母圖、同一套多深度重寫程式、交接用 AIG 與檢查工具 |
| [../benchmarks/truth/](../benchmarks/truth/) | repo 內既有的原始真值表，生成與驗證都需要 |

## 需要什麼

所有指令從專案根目錄執行。單獨生成 15 題起點只需 Python 3.10 以上的標準函式庫。執行完整搜尋請在 **WSL** 使用專案固定版本的 Berkeley ABC `ff1075f9`。預設執行檔是 `/opt/abc-ff1075f9/abc`，同一目錄需有 `abc.rc`；若 ABC 在其他位置，把環境變數 `ABC` 設為該執行檔的絕對路徑。所有實驗都用這一版 ABC，不要換成較新的 upstream。

## 只跑 Area 一輪

以下示範直接執行 Area，使用 v2b：kNN 排程（`k=5`）、以本輪實際收益修正預測（`--memory`）、不加固定成本（`--overhead 0`）、40% 的 worker 時間保留給最淺層面積最小的起點（`--root-quota 0.4 --root-smallest`），並保留比起點更淺的結果（`--keep-shallower`）。預設 2 個 worker、一輪 3600 秒；沒有可做的動作時（都試過，或放不進剩餘時間）提早結束。

`--keep-shallower` 是正式設定的一部分，請勿省略。多深度起點由 Python 重寫產生、未經 ABC 整理，`&dc3`、`&resyn3rs` 這類動作常同時減少深度與 AND 數（92 個起點上 184 次中有 118 次）。加了這個參數，這些更淺的結果通過等價檢查後會進入 archive 並繼續壓縮；沒加的話只記在 `shallower.csv`，本輪不會再處理。

```sh
python3 area/online.py --bench ex276 --input-dir area/truth_study/starts/ex276 --out runs/ex276_area \
  --scheduler knn --k 5 --memory --overhead 0 --root-quota 0.4 --root-smallest --keep-shallower
```

預設讀取 `area/pool/`，如需明確指定可加 `--pool area/pool`。每題每輪請使用新的輸出目錄，程式成功結束後再讀取結果。工作路徑請避免空白，以符合目前 ABC 的指令格式。

| 輸出檔 | 如何使用 |
|---|---|
| `front.csv` | 本輪前緣，欄位 `L,A,path` 分別為 AND 層數、AND 數與 AIG 絕對路徑。路徑可能指向原輸入，交接前請保留該資料夾 |
| `shallower.csv` | 只在未加 `--keep-shallower` 且有更淺的結果時產生；正式設定下更淺的結果已在 `front.csv` 中。若出現此檔且下游也需要這些電路，請合併讀取相同的三個欄位 |
| `nodes.csv`、`progress.csv`、`actions.csv` | 供追蹤搜尋歷程。沒有執行動作時可能沒有 `actions.csv` |

## 從原始真值表重建起點

一般串接可直接使用已提交的 92 個檔案。重建與查驗只需 Python。第一步會更新 `truth_study/aig/` 的母圖及 `metrics.csv`。第二步請指定尚不存在的目錄。

```sh
python3 area/truth_study/run.py
python3 area/truth_study/depths.py --out area/data/rebuilt_starts
python3 area/truth_study/check_starts.py area/data/rebuilt_starts
```
