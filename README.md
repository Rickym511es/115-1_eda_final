# IWLS 2026 Programming Contest

電子設計自動化導論期末專題。輸入 truth table，輸出一組功能相同、在 area（AND 數）和 delay（層數）之間取捨的 AIG。15 題測試集的最終結果在 `submission/`。

## Package / Environment

- Linux。我們用 Windows 的 WSL2（Ubuntu）
- Python 3，只用到標準函式庫（測過 3.13 和 3.14）。matplotlib 是選用的，只拿來畫 Pareto 圖，沒裝也能跑
- 編譯 ABC 需要 git、make、gcc/g++。Ubuntu 上可以用下面這行安裝：

```bash
sudo apt install git build-essential
```

## How to Compile

程式都是 Python，不用編譯。需要編譯的只有 ABC，版本是 commit `ff1075f9`。裝好上一節的套件後執行：

```bash
cd ~
git clone https://github.com/berkeley-abc/abc.git abc-ff1075f9
cd abc-ff1075f9
git checkout ff1075f9
make -j8 ABC_USE_NO_READLINE=1
```

編譯在 2 核心的機器上大約 7 分鐘。編好之後設定 ABC 的路徑，並確認可以執行：

```bash
export ABC_BIN=~/abc-ff1075f9/abc
"$ABC_BIN" -c "version"
```

- 每開一個新的 terminal 都要重新 `export ABC_BIN`
- 請用 `ff1075f9` 這個版本。換成其他版本的 ABC，結果的數字會不同

## Execution Command

以下指令都在專案根目錄執行，執行前要先 `export ABC_BIN`。

**請把專案放在路徑中沒有空白的資料夾**（例如 `~/eda_final`），路徑含空白時程式會出錯。

**快速測試**：只跑 ex275 一題，約 10 分鐘：

```bash
python3 src/pipeline.py --cases ex275 --rounds 2 --area-budget 300
```

**完整流程**：15 題測試集，`submission/` 就是這行產生的。我們的電腦（12 執行緒）跑了約 11.6 小時：

```bash
python3 src/pipeline.py --rounds 3
```

執行結果：

- `final/`：交件用的 AIG，檔名 `ex2NN_LLL.aig`（LLL 是層數），另外打包成 `NTU_EDA_final.zip`
- `work/summary.csv`：各輪的分數；`work/plots/`：Pareto 圖

如果上一次的 `work/`、`final/` 或 zip 還在，pipeline 會直接停止，請先把它們搬走或改名。

**Demo**：

1. 用 ex265 示範各個方法，幾秒鐘就跑完，結果的網頁在 `demo/methods_ex265/index.html`：

   ```bash
   python3 src/demo_methods.py
   ```

2. 把一次 pipeline 執行的每一輪 Pareto 曲線畫成網頁，可以看到每一輪新增了哪些點、分數怎麼變。例如跑完上面的快速測試之後：

   ```bash
   python3 src/demo_rounds.py work --out demo/rounds_live.html
   ```

   `demo/rounds.html` 是 `submission/` 那次完整執行（15 題、3 輪）的結果，可以直接打開。

## Based on Others' Work

**ABC**：所有邏輯最佳化都是用 Python 呼叫 ABC 的指令完成的（例如 `resyn2`、`&dch`、`&if`、`&deepsyn`、`&rrr2`、`&eslim2`、`&cec`）。ABC 的原始碼我們沒有修改。其中 `&eslim2` 是 eSLIM（Reichl、Slivovsky、Szeider，SAT 2024）在 ABC 裡的實作。

**比賽資料**：`benchmarks/truth/`（truth table）和 `results/pareto_tables/`（VBS）來自 IWLS 2026 比賽，只拿來當輸入和算分數，沒有修改。

其他程式都是我們自己寫的：

- `src/`：產生初始 AIG（`gen_initial.py`）、串接各模組的多輪流程（`pipeline.py`）、demo
- `delay/`：壓 delay 的模組
- `area/`：壓 area 的模組。其中 `area/truth_study/` 是針對這 15 題逐題分析出來的算術結構，只適用於這 15 題，不是通用的方法
