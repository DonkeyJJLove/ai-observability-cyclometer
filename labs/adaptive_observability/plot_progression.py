"""Optional research figure from closed artifacts; matplotlib is not a runtime dependency."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean


def plot(progression, output, pilot=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    progression, output = Path(progression), Path(output)
    summary = json.loads((progression / "summary.json").read_text(encoding="utf-8"))
    details = json.loads((progression / "detail-index.json").read_text(encoding="utf-8"))
    points = [0, 8, 32, 128]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(2, 2, figsize=(13.2, 8.5), constrained_layout=True)
    colors = {"frozen": "#667085", "adaptive": "#1261A0"}
    for arm, label in (("baseline", "Świeża pamięć + uczenie w prefiksie"),
                       ("candidate", "Trwały checkpoint + ten sam prefiks")):
        values = [summary["checkpoints"][str(cp)]["forecast"][arm + "_macro_accuracy"]*100 for cp in points]
        axes[0, 0].plot(range(4), values, marker="o", linewidth=2.3, label=label,
                        color=colors["frozen" if arm == "baseline" else "adaptive"])
    axes[0, 0].set(xticks=range(4), xticklabels=points, ylim=(0, 105),
                   xlabel="Zakończone przepływy rozwojowe", ylabel="Trafność motywu (%)",
                   title="A. Prognozowanie — wszystkie okazje, także abstencje")
    axes[0, 0].legend(loc="lower right", fontsize=8)
    axes[0, 0].grid(axis="y", alpha=.2)

    for regime, label in (("stable", "Powtarzalny"), ("late_change", "Późna zmiana"),
                          ("returning", "Powrót"), ("stochastic", "Losowa zmiana")):
        group = summary["forecast_by_regime_descriptive"][regime]
        if group["streams"]:
            axes[0, 1].plot(range(4), [group["checkpoints"][str(cp)]["adaptive"]["macro_accuracy"]*100
                                      for cp in points], marker="o", label=f"{label}, n={group['streams']}")
    axes[0, 1].set(xticks=range(4), xticklabels=points, ylim=(0, 105),
                   xlabel="Zakończone przepływy rozwojowe", ylabel="Trafność motywu (%)",
                   title="B. Pamięć w różnych reżimach — opisowo")
    axes[0, 1].legend(fontsize=8, loc="lower right")
    axes[0, 1].grid(axis="y", alpha=.2)

    raw = mean(row["raw_bytes"] for row in details if row["checkpoint"] == 128 and row["arm"] == "frozen")
    current = summary["checkpoints"]["128"]["bytes"]
    sizes = [raw/1024, current["baseline_mean"]/1024, current["candidate_mean"]/1024]
    bars = axes[1, 0].bar(["Pełne dane", "Faktoryzacja", "Faktoryzacja\ni pamięć"], sizes,
                          color=["#98A2B3", "#3779AD", "#123F65"])
    axes[1, 0].bar_label(bars, fmt="%.2f", padding=3)
    axes[1, 0].set(ylabel="Średni rozmiar (KiB)", ylim=(0, max(sizes)*1.24),
                   title="C. Cała reprezentacja, słownik i wartości w cenie")
    axes[1, 0].grid(axis="y", alpha=.2)

    if pilot:
        episodes = [json.loads(line) for line in (Path(pilot) / "episodes.jsonl").read_text(encoding="utf-8").splitlines()]
        labels, values, n = [], [], []
        for model in ("bielik", "gpt-oss-20b"):
            for arm in ("raw", "factored"):
                rows = [r for r in episodes if r["model"] == model and r["arm"] == arm]
                tokens = [(r["model_call"].get("receipt", {}).get("token_usage") or {}).get("prompt_tokens") for r in rows]
                labels.append(("Bielik" if model == "bielik" else "gpt-oss") + "\n" + ("pełne dane" if arm == "raw" else "struktury"))
                known = [value for value in tokens if type(value) is int]
                values.append(mean(known) if known else None)
                n.append(f"{len(known)}/{len(rows)}")
        bars = axes[1, 1].bar(labels, [v if v is not None else float("nan") for v in values],
                              color=["#98A2B3", "#1261A0", "#98A2B3", "#1261A0"])
        axes[1, 1].bar_label(bars, labels=[f"{v:.0f}\nn={count}" if v is not None else f"brak\nn={count}" for v, count in zip(values, n)], padding=3)
        axes[1, 1].set(ylabel="Tokeny pełnego wejścia modelu", ylim=(0, max([v for v in values if v is not None] or [1])*1.3),
                       title="D. Pilot lokalny — liczniki zgłoszone przez serwery")
        axes[1, 1].grid(axis="y", alpha=.2)
    else:
        axes[1, 1].axis("off")
        axes[1, 1].text(.05, .6, "Brak dołączonego pilota modeli.\nKoszt tokenów pozostaje niezmierzony.", fontsize=13)
    fig.suptitle("Pamięć metastruktury: prognoza, reprezentacja i koszt wejścia", fontsize=17, weight="bold")
    fig.supxlabel("Skończone własne przepływy. Krzywe opisowe; brak kwalifikacji przewagi operacyjnej i rankingu modeli.", fontsize=10)
    if output.exists():
        raise ValueError("refusing_existing_figure")
    fig.savefig(output, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--progression", type=Path, required=True)
    parser.add_argument("--pilot", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plot(args.progression, args.output, args.pilot)


if __name__ == "__main__":
    main()
