"""Plot the corrected experiment's 15 test fronts against the repository's VBS."""
import csv
import os
import sys
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter, MaxNLocator, NullFormatter

V2 = Path(__file__).resolve().parents[1]
REPO = V2.parents[1]
sys.path.insert(0, str(REPO / "area/tools"))
from analyze_batch import load_vbs, pareto, score, smallest_within

DATA = V2 / "data/redo/online/test"
OUT = V2 / "docs/figures/test_vs_vbs"
RUNS = ("random", "exhaustive", "action", "knn", "action_keep")
LABEL = {"vbs": "競賽最佳 VBS", "merged": "五次搜尋合併", "knn": "kNN",
         "random": "Random", "exhaustive": "Exhaustive", "action": "Action-only",
         "action_keep": "Action-only + keep", "input": "起始 AIG"}
STYLE = {"vbs": ("#292d35", (0, (2, 2)), 1.8), "merged": ("#068474", "-", 3.0),
         "knn": ("#6b42b6", (0, (5, 2)), 1.65), "random": ("#a55d08", "-", 1.4),
         "exhaustive": ("#4579a3", "-.", 1.4), "action": ("#c4564b", "--", 1.6),
         "action_keep": ("#318b74", (0, (1, 2)), 2.0), "input": ("#be8737", "-.", 1.5)}
WIN = "#b14022"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def saved_points(path):
    points = []
    for row in read_csv(path):
        point = int(row["L"]), int(row["A"])
        aig = Path(row["path"])
        if not aig.is_file():
            suffix = row["path"].replace("\\", "/").split("/" + REPO.name + "/")
            if len(suffix) == 2:
                aig = REPO / suffix[1]
        with aig.open("rb") as stream:
            header = stream.readline().split()
        if header[0] != b"aig" or int(header[5]) != point[1]:
            raise ValueError(f"AIG area disagrees with {path}: {aig}")
        points.append(point)
    return points


def load_case(bench):
    vbs = load_vbs(bench)
    nodes = read_csv(DATA / f"{bench}_knn" / "nodes.csv")
    inputs = [(int(row["L"]), int(row["A"])) for row in nodes if row["action"] == "input"]
    curves = {"vbs": pareto(vbs.items()), "input": pareto(inputs)}
    assert curves["input"]
    delivered = []
    for run in RUNS:
        directory = DATA / f"{bench}_{run}"
        curves[run] = saved_points(directory / "front.csv")
        assert curves[run] and curves[run] == pareto(curves[run])
        delivered.extend(curves[run])
        shallow = directory / "shallower.csv"
        if shallow.exists():
            delivered.extend(saved_points(shallow))
    curves["merged"] = pareto(delivered)
    assert list(sorted(vbs.items())) == curves["vbs"]
    return curves, vbs


def mark_improvements(ax, case, vbs, high):
    points = [(l, smallest_within(case["merged"], l)) for l in vbs if l <= high]
    wins = [(l, a) for l, a in points if a is not None and a < vbs[l]]
    if wins:
        ax.scatter(*zip(*wins), marker="D", s=25, color=WIN, edgecolor="white",
                   linewidth=.6, zorder=10, clip_on=False)


def handles(names, wins=False):
    lines = [Line2D([], [], color=STYLE[n][0], linestyle=STYLE[n][1],
                    lw=STYLE[n][2], label=LABEL[n]) for n in names]
    if wins:
        lines.append(Line2D([], [], marker="D", color=WIN, linestyle="none",
                            markersize=5, label="合併結果低於該層 VBS"))
    return lines


def plot(ax, case, names, domain, vbs, *, highlight=False):
    low, high = domain
    right = high + max(.35, (high-low)*.025)
    log = high / max(low, 1) > 8
    for name in names:
        points = [(depth, area) for depth, area in case[name] if low < depth <= high]
        left_area = smallest_within(case[name], low)
        if left_area is not None:
            points.insert(0, (low, left_area))
        if not points:
            continue
        xs, ys = map(list, zip(*points))
        color, style, width = STYLE[name]
        ax.step(xs + [right], ys + [ys[-1]], where="post", color=color,
                linestyle=style, linewidth=width, solid_capstyle="butt")
        ax.plot(xs[0], ys[0], ".", color=color, markersize=4)
    if highlight:
        mark_improvements(ax, case, vbs, high)
    if log:
        ax.set_xscale("log")
        ticks = [x for x in [5,8,12,16,24,32,48,64,96,128,192,256,384,512] if low <= x <= high]
        ax.set_xticks(ticks)
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_: f"{x:g}"))
    else:
        ax.xaxis.set_major_locator(MaxNLocator(6, integer=True, min_n_ticks=2))
    ax.set_xlim(low*.975 if log else low-.27, right)
    ax.yaxis.set_major_locator(MaxNLocator(4, integer=True))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_: f"{x:,.0f}"))
    ax.tick_params(length=0, pad=4, labelsize=9, colors="#414a54")
    ax.grid(axis="y", color="#dce1e5", lw=.65)
    ax.set_axisbelow(True)
    for side, spine in ax.spines.items():
        spine.set_visible(side in ("bottom", "left"))
        spine.set_color("#bcc4cb")


def domain(case, names):
    levels = [l for n in names for l,_ in case[n]]
    return min(levels), max(levels)


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    # Use a Traditional Chinese font for the PNG and embed it as TrueType in the PDF.
    fonts = [Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/msjh.ttc",
             Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")]
    path = next((p for p in fonts if p.is_file()), None)
    if path is None:
        raise RuntimeError("Install Microsoft JhengHei or Noto Sans CJK to render the Chinese labels.")
    font_manager.fontManager.addfont(path)
    plt.rcParams.update({"font.family":font_manager.FontProperties(fname=path).get_name(),
                         "pdf.fonttype":42, "axes.unicode_minus":False, "axes.titlelocation":"left"})
    cases = sorted(r["bench"] for r in read_csv(V2/"data/pipeline/split.csv") if r["set"]=="test")
    assert len(cases)==len(set(cases))==15
    overview, grid = plt.subplots(5, 3, figsize=(14.3,17.2))
    overview.subplots_adjust(left=.083,right=.985,top=.886,bottom=.07,hspace=.54,wspace=.25)
    overview.text(.068,.963,"15 個測試電路的面積與深度",fontsize=26,weight="bold",color="#172534")
    overview.text(.068,.936,"新版 S5 與 S5b 對照專案收錄的 VBS　／　相同深度上限下，AND 數愈低愈好。各圖右上為 VBS 分數（滿分 100）。",fontsize=13)
    overview.legend(handles=handles(["vbs","knn","merged"],True),loc="upper left",bbox_to_anchor=(.063,.925),
                    frameon=False,ncol=4,fontsize=11)
    overview.text(.015,.49,"最小 AND 數",rotation=90,va="center",fontsize=13)
    overview.text(.53,.038,"可用的最大邏輯深度（層）",ha="center",fontsize=13)
    overview.text(.068,.014,"kNN 為單次 30 分鐘。合併線取四個 S5 排程器與 S5b 的前緣，並納入記錄的等價較淺解。橫線表示可沿用較淺解。",fontsize=10)
    summary = []
    with PdfPages(OUT/"test_fronts_detail.pdf") as pdf, (OUT/"vbs_depths.csv").open("w",newline="",encoding="utf-8-sig") as f:
        writer=csv.writer(f)
        writer.writerow(["case", "VBS_depth", "VBS_AND", "input_AND", *RUNS, "merged_AND"])
        for ax,bench in zip(grid.flat,cases):
            case,vbs=load_case(bench)
            primary=("merged","knn","vbs")
            bounds = domain(case, case.keys())
            plot(ax,case,primary,bounds,vbs,highlight=True)
            ks,ms=[score(case[n],vbs) for n in ("knn","merged")]
            ax.set_title(bench,fontsize=15,weight="bold",pad=8)
            ax.set_title(f"kNN {ks:.1f}　 合併 {ms:.1f}", loc="right", fontsize=9, color="#52606b", pad=8)
            marks=[]
            for level,best in sorted(vbs.items()):
                vals=[smallest_within(case[n],level) for n in (*RUNS,"merged")]
                writer.writerow([bench, level, best, smallest_within(case["input"], level), *vals])
                marks.append("missing" if vals[-1] is None else "win" if vals[-1]<best else "tie" if vals[-1]==best else "loss")
            summary.append((bench,ks,ms,*[marks.count(n) for n in ("win","tie","loss","missing")]))
            fig,axes=plt.subplots(2,1,figsize=(11.7,8.3))
            fig.subplots_adjust(left=.11,right=.97,top=.80,bottom=.11,hspace=.58)
            fig.text(.073,.936,bench,fontsize=26,weight="bold",color="#172534")
            fig.text(.075,.894,f"VBS 分數（滿分 100）　 kNN  {ks:.1f}　　 五次搜尋合併  {ms:.1f}",fontsize=13)
            fig.legend(handles=handles(["vbs","knn","merged","input"],True),loc="upper left",bbox_to_anchor=(.068,.868),
                       ncol=5,frameon=False,fontsize=10)
            top_curves = ("input", *primary)
            plot(axes[0], case, top_curves, bounds, vbs, highlight=True)
            axes[0].set_title("起始 AIG、搜尋結果與競賽最佳曲線　｜　完整深度範圍",fontsize=12,pad=9)
            local = domain(case, RUNS)
            plot(axes[1],case,(*RUNS,"vbs"),local,vbs)
            axes[1].set_title("各次搜尋的最終前緣　｜　本次搜尋的深度範圍",fontsize=12,pad=9)
            axes[1].legend(handles=handles([*RUNS,"vbs"]),loc="upper left",bbox_to_anchor=(0,-.18),
                           ncol=6,frameon=False,fontsize=9)
            for axis in axes:
                axis.set_ylabel("最小 AND 數")
            axes[0].set_xlabel("深度上限（層）")
            fig.text(.075,.018,"兩圖橫軸皆為深度上限（層）。合併線包含已驗證的較淺解，下圖各排程器曲線取自該次搜尋的 front.csv。",fontsize=9,color="#57616c")
            pdf.savefig(fig)
            plt.close(fig)
    overview.savefig(OUT/"test_fronts_overview.png",dpi=170)
    plt.close(overview)
    print("case, kNN score, merged score, wins, ties, losses, missing")
    for b,ks,ms,*counts in summary:
        print(f"{b}: {ks:.2f}, {ms:.2f}, {counts}")
    print("means",*[round(mean(row[i] for row in summary),3) for i in (1,2)])


if __name__ == "__main__":
    main()
