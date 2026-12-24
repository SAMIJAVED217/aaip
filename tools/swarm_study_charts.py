"""Summary tables and charts from the CSV files of `python -m app.swarm.study`. Needs matplotlib.

    python tools/swarm_study_charts.py docs/study out_folder
"""

import csv
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

NAMES = {"sipp-1": "SIPP, one order", "sipp-20": "SIPP, best of 20 orders", "ilp": "ILP, all at once"}
COLORS = {"sipp-1": "#257de0", "sipp-20": "#f47230", "ilp": "#00b894"}
INK, SOFT, GRID = "#191919", "#666666", "#e6e6e6"


def load(folder: Path) -> dict:
    trials: dict = defaultdict(dict)
    for f in sorted(folder.glob("*.csv")):
        for r in csv.DictReader(f.open(encoding="utf-8")):
            trials[float(r["weight"]), int(r["cars"]), int(r["seed"])][r["planner"]] = r
    return trials


def interval(diffs: list[float]) -> tuple[float, float]:
    """95% bootstrap interval of the mean paired difference."""
    rng = random.Random(1)
    means = sorted(st.fmean(rng.choices(diffs, k=len(diffs))) for _ in range(4000))
    return means[100], means[3899]


def axes(ax) -> None:
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, colors=SOFT, labelsize=9)


def lines(ax, cars: list[int], series: dict) -> None:
    for k, ys in series.items():
        ax.plot(cars, ys, color=COLORS[k], linewidth=2, marker="o", markersize=7, markeredgecolor="white", markeredgewidth=1.5, label=NAMES[k])
    ax.set_xticks(cars)
    ax.set_xlabel("Number of cars", color=SOFT, fontsize=9)
    axes(ax)


def save(fig, handles, title: str, note: str, path: Path) -> None:
    fig.suptitle(title, x=0.01, y=0.985, ha="left", fontsize=13, fontweight="bold", color=INK)
    fig.text(0.01, 0.895, note, fontsize=9.5, color=SOFT, va="top")
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 0.0), ncols=3, frameon=False, fontsize=9.5, labelcolor=INK)
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def main() -> None:
    trials, out = load(Path(sys.argv[1])), Path(sys.argv[2])
    weights = sorted({w for w, _, _ in trials})
    cars = sorted({n for _, n, _ in trials})

    def rows(w, n, planner):
        return [t[planner] for (a, b, _), t in sorted(trials.items()) if (a, b) == (w, n)]

    def num(rs, key):
        return [float(r[key]) for r in rs]

    bad = [(k, p) for k, t in trials.items() for p, r in t.items() if r["safe"] != "True"]
    print(f"{len(trials)} problems; plans missing or not safe: {len(bad)} {bad[:8]}")
    worse = [k for k, t in trials.items() if t["ilp"]["proven"] == "True" and float(t["ilp"]["cost"]) > min(float(t["sipp-1"]["cost"]), float(t["sipp-20"]["cost"])) + 1e-3]
    print("proven ILP plans dearer than SIPP (must be none):", worse)

    print("\n| Energy weight | Cars | ILP proven | Extra cost: SIPP 1 order | SIPP 20 orders | ILP | SIPP close following | Trials with a detour by air: SIPP 1 / SIPP 20 / ILP | Median planning time (s): SIPP 1 / SIPP 20 / ILP |")
    print("|---|---|---|---|---|---|---|---|---|")
    for w in weights:
        for n in cars:
            R = {k: rows(w, n, k) for k in (*NAMES, "close-4")}
            extra = {k: st.fmean(num(v, "extra")) for k, v in R.items()}
            air = [sum(int(r["flying_cars"]) > int(r["solo_flying_cars"]) for r in R[k]) for k in NAMES]
            t = [st.median(num(R[k], "plan_s")) for k in NAMES]
            proven = sum(r["proven"] == "True" for r in R["ilp"])
            print(f"| {w:g} | {n} | {proven}/{len(R['ilp'])} | " + " | ".join(f"{extra[k]:.2f}" for k in R) + f" | {air[0]} / {air[1]} / {air[2]} | {t[0]:.2f} / {t[1]:.2f} / {t[2]:.2f} |")

    print("\nPaper's sizes (3 to 6 cars), then all sizes. Mean extra cost, reduction, paired difference with 95% interval")
    for w in weights:
        for sizes in ([n for n in cars if n <= 6], cars):
            e = {k: [x for n in sizes for x in num(rows(w, n, k), "extra")] for k in NAMES}
            m = {k: st.fmean(v) for k, v in e.items()}
            tot = {k: st.fmean([x for n in sizes for x in num(rows(w, n, k), "cost")]) for k in NAMES}
            for k in ("sipp-1", "sipp-20"):
                lo, hi = interval([a - b for a, b in zip(e[k], e["ilp"], strict=True)])
                print(f"w={w:g} n={sizes[0]}-{sizes[-1]} ILP {m['ilp']:.3f} vs {k} {m[k]:.3f}: extra -{(1 - m['ilp'] / m[k]) * 100:.0f}%, whole cost -{(1 - tot['ilp'] / tot[k]) * 100:.1f}%, difference {m[k] - m['ilp']:.3f} [{lo:.3f}, {hi:.3f}], equal in {sum(abs(a - b) < 1e-3 for a, b in zip(e[k], e['ilp'], strict=True))}/{len(e[k])}")
            ts = {k: st.fmean([x for n in sizes for x in num(rows(w, n, k), "plan_s")]) for k in NAMES}
            print("   mean planning time", {k: round(v, 3) for k, v in ts.items()})

    fig, axs = plt.subplots(1, len(weights), figsize=(10, 4.3), sharey=True)
    for ax, w in zip(axs, weights, strict=True):
        lines(ax, cars, {k: [st.fmean(num(rows(w, n, k), "extra")) for n in cars] for k in NAMES})
        ax.set_title(f"{w:.0%} weight on energy", loc="left", fontsize=10, color=INK)
        ax.set_ylim(bottom=0)
    axs[0].set_ylabel("Mean extra cost per problem", color=SOFT, fontsize=9)
    fig.subplots_adjust(left=0.07, right=0.985, top=0.76, bottom=0.23, wspace=0.08)
    save(fig, axs[0].get_lines(), "What traffic costs the cars", "Cost above driving with no other cars around. 20 problems per point. ILP: best plan found within its 40 s limit, not always proven optimal.", out / "extra-cost.png")

    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    every = {k: [st.median([x for w in weights for x in num(rows(w, n, k), "plan_s")]) for n in cars] for k in NAMES}
    lines(ax, cars, every)
    ax.set_yscale("log")
    ax.set_yticks([0.01, 0.1, 1, 10, 100], ["0.01 s", "0.1 s", "1 s", "10 s", "100 s"])
    ax.minorticks_off()
    for k, ys in every.items():
        ax.annotate(f"{ys[-1]:.2g} s", (cars[-1], ys[-1]), xytext=(9, -3), textcoords="offset points", fontsize=9, color=INK)
    fig.subplots_adjust(left=0.1, right=0.92, top=0.8, bottom=0.23)
    save(fig, ax.get_lines(), "Planning time", "Median of 60 problems per point, logarithmic scale. The ILP stops after 40 s.", out / "planning-time.png")


if __name__ == "__main__":
    main()
