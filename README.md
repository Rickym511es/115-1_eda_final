# IWLS 2026 Programming Contest

電子設計自動化導論期末專題（2026 秋）。輸入是 truth table，輸出是一組功能相同的 AIG，取 area（AND 數）和 delay（層數）的 Pareto 點。15 題測試集的最終結果在 `submission/`。

## 檔案

```
src/
  gen_initial.py       從 truth table 產生初始 AIG
  pipeline.py          串起 delay、area 模組，跑多輪後打包
  abc_runner.py        呼叫 ABC
  plot_pareto.py       畫 Pareto 圖
  demo_methods.py      demo：逐一示範各個方法
  demo_anim.py         demo：各階段 AIG 的動畫
delay/                 壓 delay 的模組（說明在 delay/delay_ver3/DELAY_MODULE.md）
area/                  壓 area 的模組（說明在 area/README.md）
benchmarks/truth/      比賽的 100 個 truth table
results/pareto_tables/ 比賽公布的 Pareto 表，最後一欄是 VBS
out/                   gen_initial.py 跑 15 題測試集的結果
submission/            最終結果（AIG、交件 zip、Pareto 圖）
demo/                  事先產生好的 demo 網頁
```

## 環境與套件

我們在 Windows 的 WSL2（Ubuntu）上開發和執行，其他 Linux 應該也可以。

- Python 3.9 以上（我們用 3.14）。除了畫圖用的 matplotlib，其他都是標準函式庫；沒裝 matplotlib 也能跑，只是不會產生圖。
- ABC，要自己編譯，放在 `abc/abc`，同一個資料夾裡要有 `abc.rc`。我們用的是 commit `c2c7046d26bb2471c594085599c9e7d4d774fabb`（2026/11/16）。ABC 裝在別的地方的話，把環境變數 `ABC_BIN` 設成執行檔的路徑。

## 編譯

程式都是 Python，不用編譯。要編譯的只有 ABC（`abc/` 沒有放進 git）：

```bash
sudo apt install build-essential libreadline-dev
git clone https://github.com/berkeley-abc/abc.git abc
cd abc
git checkout c2c7046d26bb2471c594085599c9e7d4d774fabb
make -j8
cd ..
```

編好後執行 `./abc/abc -c "&eslim2 -h"`，有印出用法就可以用了。

## 執行

指令都在專案根目錄下執行。

先產生初始 AIG：

```bash
python3 src/gen_initial.py
```

預設跑 15 題測試集，結果寫到 `out/`。要跑其他題目就加 `--cases`，例如 `--cases ex265 --out out_demo`。沒有指定 `--out` 時，`out/` 裡已經有的題目會被拒絕，不會被覆蓋。

接著跑整個流程。`submission/` 就是這行產生的，在我們的電腦上跑了大約 5 小時：

```bash
python3 src/pipeline.py --rounds 3 --area-budget 600 --r1-seeds 5
```

常用參數：

- `--cases`：要跑的題目，預設是 15 題測試集
- `--rounds`：delay → area → 合併要做幾輪
- `--focus-from 3 --min-gain 3`：第 3 輪起，只重跑上一輪分數提升 3 分以上的題目（這是預設值）
- `--area-budget`：area 模組每題每次跑幾秒
- `--r1-seeds`：第 1 輪的 area 用幾個不同的 seed 各跑一次，結果合併
- `--workers`、`--area-parallel`：同時跑幾個 ABC，以及 area 模組同時處理幾題（預設 8 和 4）
- `--init-dir`：初始 AIG 所在的資料夾，預設 `out`
- `--zip-name`：交件 zip 的檔名

中間檔和 log 都在 `work/`，各輪的分數在 `work/summary.csv`，圖在 `work/plots/`。交件的 AIG 在 `final/`，檔名是 `ex2NN_LLL.aig`（LLL 是層數），另外打包成 `NTU_EDA_final.zip`。

上一次的 `work/`、`final/` 或 zip 還在的話，pipeline 會直接停止。先把它們搬走再跑：

```bash
mv work work_old && mv final work_old/final && mv NTU_EDA_final.zip work_old/
```

`area/curve.py` 預設呼叫 `&eslim3`，但我們的 ABC 版本只有 `&eslim2`。pipeline 會先檢查 ABC 有哪一個，再用環境變數 `ESLIM_CMD` 告訴 area 模組。想自己指定的話：`ESLIM_CMD='&eslim2' python3 src/pipeline.py ...`。

已經跑完的結果要重畫圖：`python3 src/plot_pareto.py work_old`。

delay 和 area 模組也能單獨使用，用法見各自的說明文件。

### Demo

```bash
python3 src/demo_methods.py
```

用 ex265（4 位元除法器）示範每個方法，幾秒鐘就跑完。terminal 會印出每一步前後的 AND 數和層數；網頁 `demo/methods_ex265/index.html` 把每一步前後的 AIG 並排畫出來，並標出 critical path。有隨機性的指令都固定了 seed 和迭代次數，所以重跑的數字會一樣。

另一個 demo 把小電路的整個流程畫成動畫，大約 2 分鐘：

```bash
python3 src/gen_initial.py --cases ex265 --out out_demo
python3 src/pipeline.py --cases ex265 --init-dir out_demo --rounds 2 --area-budget 60 \
    --r1-seeds 2 --zip-name demo_ex265.zip
python3 src/demo_anim.py --case ex265 --init-dir out_demo
```

動畫在 `work/demo/ex265_anim.html`。

## 使用他人成果的部分

所有最佳化都是呼叫 ABC 的指令完成的，ABC 的原始碼我們沒有改。各部分用到的主要指令：

- gen_initial.py：用 `collapse`、`muxes`、`sop; fx`、`dsd` 建初始電路，`permute` 調整 variable order，再套用 `resyn2`、`dc2`、`compress2rs`、`&dch; &if`、`&synch2` 等 16 種腳本
- delay 模組：`&dch`、`&if -g`、`&sopb`、`&synch2`、`&deepsyn`、`&rewire`、`&dc2`
- area 模組：`&rrr2`、`&eslim2`／`&eslim3`（eSLIM）、`&transduction`
- 驗證：流程中用 `&cec -t`；比賽規定的 `cec -n` 拿來抽查

我們自己寫的，是「怎麼用這些指令」的部分。

gen_initial.py 對每題試 7 種建構方法和 15 種 variable order（原始、反向、交錯等 5 種，加上 10 種隨機）。建 BDD 前先把輸入重新排列，建完再排回來，然後對結果套用最佳化腳本，只留下 Pareto 點。

delay 模組是 greedy search：每一步把 `delay/delay_recipes.csv` 裡的指令組合（我們自己調參找出來的）和 7 個額外動作都試一遍，挑層數最低、面積又不超過原本 110% 的結果。

area 模組會估計處理曲線上每個點能讓整條曲線降低多少，先處理效益大的點。如果放寬層數（+25%、+50%、+100% 或不限）能換到更小的電路，也會接受。

pipeline.py 把上面這些串成多輪的流程，負責合併、驗證、挑出要再跑一輪的題目，最後打包。

比賽提供的 truth table（`benchmarks/truth/`）和 Pareto 表（`results/pareto_tables/`）只拿來當輸入和算分數，沒有修改。
