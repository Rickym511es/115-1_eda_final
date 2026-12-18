# Area：AIG 面積最佳化

## 給負責串接流程的組員

**這 15 題的第一輪起點只讀 [starts/](starts/)。請勿呼叫舊 AIG 產生器，也不要另外混入其他起點。**

1. 從 repo 根目錄讀取 `area/starts/<bench>/*.aig`，每題把該資料夾的**檔案全部**交給第一輪。例如 ex273 應載入 14 個深度：L16–23 的 8 個來自組員的 input curve，L25–48 的 6 個來自結構多深度起點。
2. 若從 [manifest.csv](starts/manifest.csv) 讀取，按 `bench` 篩選，再用**清單所在目錄**拼接 `aig` 欄。`source` 欄是 `truth`（結構多深度起點）或 `team`（組員的 input curve），`origin` 欄只記錄來源檔案，不要另外載入。
3. 直接執行 `area/online.py` 時，這 15 題預設就會讀取 `area/starts/<bench>`，並核對清單、雜湊、真值表與 A/L。第一輪也可以明確指定下方的 `--input-dir`。若驗證失敗請停止，不要回退到舊版輸入。
4. 下一輪若要換成上游交來的電路，使用 `--input-dir <新目錄>`，每個目錄只放同一題的 AIG。此時不要加 `--structural-roots`，避免追加第一輪的起點。

`starts/` 已經包含 `truth_study/starts/` 和 `out/*/<bench>/pareto/` 每個深度面積最小的點，**請勿再另外加入**這兩個來源，也不要混用 `src/gen_initial.py`、`area/data/github_in/`、舊的 `round1/inputs/` 或封存快照。`area/truth_study/aig/` 中的 22 個檔案是重建用母圖。分支 `area` 的 `area/archive/` 保留舊版本，正式模組不依賴其中任何檔案。

## 第一輪起點（starts/）

[build_starts.py](build_starts.py) 把兩條起點線合併成一條：兩個來源涵蓋到的**每一個深度都保留一個點**，也就是該深度 AND 數最小的 AIG。即使更淺的點 AND 數更少，這個深度的點仍會保留，讓搜尋可以從每個已有的深度出發：

| 來源 | 位置 | 內容 |
|---|---|---|
| `truth` | [truth_study/starts/](truth_study/README.md#多深度起點) | 由真值表推導結構後重寫出的多深度起點，15 題共 102 個 |
| `team` | `out/<size>/<bench>/pareto/` | 組員原本獨立產生的 input AIG curve，也就是 v2b 的輸入（不含 structure screen），15 題共 98 個 |

每個來源檔案在比較前都會對真值表的全部列做模擬驗證。A/L 是 AIG 本體的 AND 數與 AND 層數，與 `online.py` 載入時用 ABC 量到的相同。同一深度有多個點時只留 AND 數最小的一個，L、A 都相同時保留 `truth` 的版本。結構起點中標為 `pareto=0` 的點也照這個規則處理。輸出檔只保留 AIGER 本體（去掉符號表與註解）。

合併後共 **178 個 AIG**，每題 8–21 個，每個深度一個。粗體標出被保留的 `truth` 點，其餘都來自 `team`。ex200 在 L47 以上的點來自 truth_study 的算術版母圖（定點乘法求 2^t，見 [EXPERIMENTS.md](truth_study/EXPERIMENTS.md#ex200)），面積約為淺層查表結構的一半以下：

| 題號 | 點數 | 起點線 A/L（由淺到深） |
|---|---:|---|
| ex200 | 21 | 5537/14、4312/15、**3993/16**、3868/17、3791/19、3674/21、**1928/47、1906/49、1639/56、1628/57、1600/58、1582/59、1525/61、1524/62、1495/63、1462/65、1416/73、1385/74、1333/97、1286/99、1285/101** |
| ex212 | 9 | 365/8、330/9、**288/10**、296/11、**294/12**、271/15、268/16、**280/17、292/18** |
| ex226 | 11 | 49425/16、49150/17、39930/19、**29059/20、29165/21、29761/22、30457/23、31460/24**、34186/25、**31464/26**、34100/27 |
| ex246 | 10 | 795/12、770/13、747/14、**333/21、318/22、294/23、286/24、282/25、265/26、258/27** |
| ex252 | 9 | 2344/15、2275/16、**188/20、158/21、159/22、163/23、216/24、203/25**、1992/32 |
| ex262 | 12 | 2916/13、2883/14、2042/15、1814/16、1711/17、1607/18、**279/19、253/20、244/21、251/22、223/25、245/26** |
| ex273 | 14 | 21546/16、21501/17、12829/18、11521/19、10887/20、10752/21、10670/22、10439/23、**877/25、788/28、778/30、741/32、718/37、669/48** |
| ex275 | 8 | 43/7、42/8、**55/11、51/12、52/17、45/18、45/20、46/22** |
| ex276 | 10 | 120/9、107/10、105/11、100/12、96/16、**111/18、104/19、93/22、93/24、83/29** |
| ex277 | 12 | 299/10、279/11、250/12、241/13、229/14、**227/22、197/25、187/29、171/34、168/37、157/39、132/42** |
| ex278 | 11 | 685/12、605/13、531/14、515/15、476/17、**342/28、276/34、251/46、246/49、228/52、192/57** |
| ex281 | 14 | 2221/13、2083/14、2005/15、**248/16**、1388/17、**199/18**、1224/19、**177/20**、1156/21、1097/22、1009/26、**130/28、129/30、131/31** |
| ex282 | 14 | 2881/15、2823/16、1754/17、**282/18、214/20**、1423/21、**196/22**、1417/23、1310/24、1299/25、**178/26**、1130/27、**139/30、138/32** |
| ex293 | 10 | **757/13、656/14、657/15、661/16**、8989/17、**662/18、670/20**、8400/21、8296/22、8173/24 |
| ex297 | 13 | 40401/16、34148/18、33554/19、33060/20、32696/21、32204/22、32180/23、**6560/33、6436/34、6282/38、6246/39、6261/40、6353/41** |

被較淺的點支配的起點（例如 ex212 的 296/11）同樣會載入 `online.py` 的 archive，但 `online.py` 的 ladder 動作只作用在前緣上的點，所以這些起點只會被其他動作選到，而且要排程器預估有收益才會被選。

```sh
# 在 repo 根目錄檢查 starts/，不會產生或覆寫起點
python3 area/build_starts.py check
# 從兩個來源重新產生 starts/（會覆寫）
python3 area/build_starts.py build
```

## 模組與資料

| 位置 | 串接用途 |
|---|---|
| [online.py](online.py) | 每次處理一題，輸出該輪的面積與深度前緣 |
| [library.py](library.py) | ABC 指令、面積與深度量測、等價檢查及品質函數 |
| [structural_inputs.py](structural_inputs.py) | 載入起點清單，檢查各檔案 |
| [starts/](starts/) | 15 題第一輪的起點線，含 `manifest.csv` |
| [build_starts.py](build_starts.py) | 產生與檢查 `starts/`，只需 Python 標準函式庫 |
| [pool/](pool/) | 已訓練的 kNN 資料，含 `snapshots.csv`、`S2.csv`、`S3.csv` 與分組表 `split.csv`，無須重新訓練 |
| [truth_study/](truth_study/README.md) | 15 題模型、母圖、同一套多深度重寫程式與檢查工具；其多深度起點是 `starts/` 的來源之一 |
| [../out/](../out/) | 組員的初始 AIG；`out/<size>/<bench>/pareto/` 是 `starts/` 的另一個來源 |
| [../benchmarks/truth/](../benchmarks/truth/) | repo 內既有的原始真值表，生成與驗證都需要 |

## 需要什麼

所有指令從專案根目錄執行。單獨生成 15 題起點只需 Python 3.10 以上的標準函式庫。執行完整搜尋請在 **WSL** 使用專案固定版本的 Berkeley ABC `ff1075f9`。預設執行檔是 `/opt/abc-ff1075f9/abc`，同一目錄需有 `abc.rc`；若 ABC 在其他位置，把環境變數 `ABC` 設為該執行檔的絕對路徑。所有實驗都用這一版 ABC，不要換成較新的 upstream。

## 只跑 Area 一輪

以下示範直接執行 Area，使用 v2b：kNN 排程（`k=5`）、以本輪實際收益修正預測（`--memory`）、不加固定成本（`--overhead 0`）、40% 的 worker 時間保留給最淺層面積最小的起點（`--root-quota 0.4 --root-smallest`），並保留比起點更淺的結果（`--keep-shallower`）。預設 2 個 worker、一輪 3600 秒；沒有可做的動作時（都試過，或放不進剩餘時間）提早結束。

`--keep-shallower` 是正式設定的一部分，請勿省略。結構多深度起點由 Python 重寫產生、未經 ABC 整理，`&dc3`、`&resyn3rs` 這類動作常同時減少深度與 AND 數（在先前的 92 個結構起點上，184 次中有 118 次）。加了這個參數，這些更淺的結果通過等價檢查後會進入 archive 並繼續壓縮；沒加的話只記在 `shallower.csv`，本輪不會再處理。

```sh
python3 area/online.py --bench ex276 --input-dir area/starts/ex276 --out runs/ex276_area \
  --scheduler knn --k 5 --memory --overhead 0 --root-quota 0.4 --root-smallest --keep-shallower
```

預設讀取 `area/pool/`，如需明確指定可加 `--pool area/pool`。每題每輪請使用新的輸出目錄，程式成功結束後再讀取結果。工作路徑請避免空白，以符合目前 ABC 的指令格式。

| 輸出檔 | 如何使用 |
|---|---|
| `front.csv` | 本輪前緣，欄位 `L,A,path` 分別為 AND 層數、AND 數與 AIG 絕對路徑。路徑可能指向原輸入，交接前請保留該資料夾 |
| `shallower.csv` | 只在未加 `--keep-shallower` 且有更淺的結果時產生；正式設定下更淺的結果已在 `front.csv` 中。若出現此檔且下游也需要這些電路，請合併讀取相同的三個欄位 |
| `nodes.csv`、`progress.csv`、`actions.csv` | 供追蹤搜尋歷程。沒有執行動作時可能沒有 `actions.csv` |

## 從原始真值表重建起點

一般串接可直接使用已提交的 `starts/`。重建與查驗只需 Python。第一步會更新 `truth_study/aig/` 的母圖及 `metrics.csv`。第二步請指定尚不存在的目錄。重建出的結構起點要先放回 `truth_study/starts/`（含 `manifest.csv`），再用 `build_starts.py build` 與組員的 curve 合併成新的 `starts/`。

```sh
python3 area/truth_study/run.py
python3 area/truth_study/depths.py --out area/data/rebuilt_starts
python3 area/truth_study/check_starts.py area/data/rebuilt_starts
# 把 area/data/rebuilt_starts 換到 area/truth_study/starts 之後
python3 area/build_starts.py build
python3 area/build_starts.py check
```
