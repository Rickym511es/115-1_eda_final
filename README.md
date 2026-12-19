# IWLS 2026 Programming Contest

電子設計自動化導論期末專題（2026 秋）。輸入是 truth table，輸出是一組功能相同的 AIG，取 area（AND 數）和 delay（層數）的 Pareto 點。15 題測試集的最終結果在 `submission/`，說明見 `submission/README.md`。

## 檔案

```
src/
  gen_initial.py         從 truth table 產生初始 AIG（輸出到 out/）
  pipeline.py            串起 area、delay 模組，跑多輪後打包
  abc_runner.py          呼叫 ABC
  plot_pareto.py         畫 Pareto 圖
  demo_methods.py        demo：逐一示範各個方法
  demo_anim.py           demo：各階段 AIG 的動畫
area/                    壓 area 的模組（說明在 area/README.md）
  online.py              一次處理一題的搜尋程式
  starts/                15 題第一輪的起點，由 build_starts.py 產生
  truth_study/           15 題逐題推導的結構起點，是 starts/ 的來源之一
  pool/                  搜尋排程用的 kNN 資料
delay/                   壓 delay 的模組（說明在 delay/delay_ver3/DELAY_MODULE.md）
benchmarks/truth/        比賽的 100 個 truth table
results/pareto_tables/   比賽公布的 Pareto 表，最後一欄是 VBS
out/                     gen_initial.py 跑 15 題測試集的 Pareto 點（out/<size>/<題>/pareto/），是 starts/ 的來源之一
submission/              最終結果（AIG、交件 zip、Pareto 圖）
```

## 環境與套件（Package / Environment）

我們在 Windows 的 WSL2（Ubuntu）上開發和執行。

- Python 3.10 以上（我們用 3.14）。除了畫圖用的 matplotlib，其他都是標準函式庫；沒裝 matplotlib 也能跑，只是不會產生圖。要畫圖的話，裝 `python3-matplotlib`（apt）或在 conda／venv 裡 `pip install matplotlib`。
- ABC，commit `ff1075f9`（2026/12/10）。area 模組是照這個版本寫的，所以整個流程（delay、area、等價驗證）都用這一版。
- 編譯 ABC 需要 git、make、gcc/g++。Ubuntu 上沒有的話：`sudo apt install git build-essential`。

## 編譯（How to Compile）

程式都是 Python，不用編譯。要編譯的只有 ABC：

```bash
cd ~
git clone https://github.com/berkeley-abc/abc.git abc-ff1075f9
cd abc-ff1075f9
git checkout ff1075f9
make -j8 ABC_USE_NO_READLINE=1
```

如果已經裝了 `libreadline-dev`，最後一行也可以只打 `make -j8`。

編好之後設定環境變數，pipeline 和 delay 模組會讀這個路徑，pipeline 也會把它傳給 area 模組：

```bash
export ABC_BIN=~/abc-ff1075f9/abc
```

`abc.rc` 要和執行檔放在同一個資料夾（clone 下來就有）。每次開新的 terminal 都要重新 export。

## 執行（Execution Command）

指令都在專案根目錄下執行，執行前要先 `export ABC_BIN`（見上一節）。

### 0. 快速測試

完整流程要跑將近 12 小時。只想確認程式能跑的話，可以只跑 ex275 一題、兩輪、area 每輪 300 秒：

```bash
python3 src/pipeline.py --cases ex275 --rounds 2 --area-budget 300
```

在 2 核心的 Ubuntu 上大約 10 分鐘。最後會印出各輪分數，AIG 寫在 `final/`，另外打包成 `NTU_EDA_final.zip`。跑完之後如果還要跑其他指令，要先把 `work/`、`final/` 和 zip 搬走（見第 2 步最後）。

### 1. 第一輪的起點

`area/starts/` 已經附上，直接跑第 2 步就可以。檢查 starts 的指令（只讀不寫）：

```bash
python3 area/build_starts.py check
```

`out/` 只附上各題的 `pareto/`，`build_starts.py` 會讀這些檔案。要重新跑 `gen_initial.py` 的話，請寫到另一個資料夾，不然會覆蓋掉附上的 `pareto/`：

```bash
python3 src/gen_initial.py --out out_new
```

`area/starts/<題>/` 是兩個來源合併的結果：`out/<size>/<題>/pareto/`，以及 `area/truth_study/starts/`。每個深度只留 AND 數最小的電路。重新產生 starts 的步驟見 `area/README.md`。

### 2. 執行整個流程

`submission/` 就是這行產生的，在我們的電腦（12 執行緒）上跑了 695 分鐘，約 11.6 小時：

```bash
python3 src/pipeline.py --rounds 3
```

流程如下：

1. 第 1 輪：每題把 `area/starts/<題>/` 裡的全部電路交給 area 模組（`area/online.py`），跑完後合併
2. 第 2、3 輪：先跑 delay 模組，再把合併結果和 delay 的結果一起交給 area 模組，最後合併
3. 第 3 輪只重跑第 2 輪分數提升 3 分以上的題目
4. 每次合併都會和 truth table 做等價驗證（CEC），再取 Pareto 點

常用參數：

- `--cases`：要跑的題目，預設是 15 題測試集
- `--rounds`：要跑幾輪
- `--area-budget`：area 模組每題每輪的秒數，預設 3600
- `--area-parallel`、`--workers`：area 模組同時處理幾題，以及同時跑幾個 ABC（預設 4 和 8，所以每題 2 個 worker）
- `--focus-from 3 --min-gain 3`：從第 3 輪開始，只重跑上一輪分數提升 3 分以上的題目（這是預設值）
- `--no-starts`：不讀 `area/starts/`，第一輪的起點全部改用 `gen_initial.py` 的結果
- `--init-dir`：沒有 starts 的題目，到這個資料夾找 `gen_initial.py` 的結果，預設 `out`
- `--zip-name`：交件 zip 的檔名

中間檔和 log 都在 `work/`，各輪的分數在 `work/summary.csv`，圖在 `work/plots/`。交件的 AIG 在 `final/`，檔名是 `ex2NN_LLL.aig`（LLL 是層數），另外打包成 `NTU_EDA_final.zip`。

上一次的 `work/`、`final/` 或 zip 還在的話，pipeline 會直接停止。先把它們搬走再跑：

```bash
mv work work_old && mv final work_old/final && mv NTU_EDA_final.zip work_old/
```

已經跑完的結果要重畫圖：`python3 src/plot_pareto.py work_old`。

area 和 delay 模組也能單獨使用，用法見各自的說明文件。

### 3. Demo

```bash
python3 src/demo_methods.py
```

用 ex265（4 位元除法器）把每個方法各跑一次，幾秒鐘就跑完。terminal 會印出每一步前後的 AND 數和層數；網頁 `demo/methods_ex265/index.html` 把每一步前後的 AIG 並排畫出來，並標出 critical path。有隨機性的指令都固定了 seed 和迭代次數，同一版 ABC 重跑的數字會一樣。

另一個 demo 把小電路的整個流程畫成動畫。ex265 不在 `area/starts/` 裡，所以第一輪會用 `gen_initial.py` 的結果：

```bash
python3 src/gen_initial.py --cases ex265 --out out_demo
python3 src/pipeline.py --cases ex265 --init-dir out_demo --rounds 2 --area-budget 300 \
    --zip-name demo_ex265.zip
python3 src/demo_anim.py --case ex265 --init-dir out_demo
```

動畫在 `work/demo/ex265_anim.html`。area 的時間太短時（例如 60 秒），`online.py` 只放得進 `&dc3`、`&resyn3rs` 這類很快的動作，會提早結束。

## 使用他人成果的部分（Based on Others' Work）

### ABC

所有的邏輯最佳化都是呼叫 ABC 的指令完成的，ABC 的原始碼我們沒有改。各部分用到的主要指令：

- gen_initial.py：用 `collapse`、`muxes`、`sop; fx`、`dsd` 建初始電路，`permute` 調整 variable order，再套用 `resyn2`、`dc2`、`compress2rs`、`&dch; &if` 等 16 種腳本
- delay 模組：`&dch`、`&if -g`、`&sopb`、`&synch2`、`&deepsyn`、`&rewire`、`&dc2`
- area 模組：`&dc3`、`&resyn3rs`、`&rrr2`、`&eslim2`、`&deepsyn`、`&transtoch2`
- 驗證：流程中用 `&cec`；比賽規定的 `cec -n` 拿來抽查

area 模組用到的 `&eslim2` 是 eSLIM 演算法（Reichl、Slivovsky、Szeider，SAT 2024）在 ABC 裡的實作。

### 比賽提供的資料

`benchmarks/truth/` 的 truth table 和 `results/pareto_tables/` 的 Pareto 表（含 VBS）來自 IWLS 2026 比賽。我們只拿來當輸入和計算分數，沒有修改內容。

### 我們自己寫的部分

gen_initial.py 對每題試 7 種建構方法和 15 種 variable order（原始、反向、交錯等 5 種，加上 10 種隨機）。建 BDD 前先把輸入重新排列，建完再排回來，然後對結果套用最佳化腳本，只留下 Pareto 點。

`area/truth_study/` 是針對 15 題測試集逐題分析的結果：先從 truth table 判斷每題是什麼函數（例如指數、浮點乘法、平方、開根號、位元旋轉），再用 Python 直接建出對應的算術結構，並產生不同深度的版本。這部分只適用於這 15 題，不是通用的方法；其他題目沒有這種起點。

`area/build_starts.py` 把 truth_study 的起點和 gen_initial.py 的 Pareto 點合併，每個深度留一個 AND 數最小的電路，作為第一輪的起點。

area 模組（`area/online.py`）在時間限制內反覆挑選「從哪個電路出發、做哪個 ABC 動作、用哪個 seed」。挑選的依據是預估每秒能讓 Pareto 曲線改善多少；預估值來自 `area/pool/` 裡和目前電路最接近的 k 筆紀錄。這些紀錄是在其他題目上收集的，不包含 15 題測試集。搜尋過程中，也會用這次實際得到的效果修正預估。

delay 模組是 greedy search：每一步把 `delay/delay_recipes.csv` 裡的指令組合（我們自己調參找出來的）和 7 個額外動作都試一遍，挑層數最低、面積又不超過原本 110% 的結果。

pipeline.py 把上面這些串成多輪的流程，負責合併、驗證、挑出要再跑一輪的題目，最後打包。
