"""Generate descriptive figures from the recorded Docker data; requires matplotlib."""
from pathlib import Path
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

root = Path(__file__).resolve().parent
report = json.loads((root / "docker-49176246871/run/perception-matrix/report.json").read_text())
labels = ["Stały wzorzec", "Okresowy wzorzec", "Zmiana reżimu", "Pojedyncza nowość",
          "Nowe wersje", "Nowe ślady", "Zmienny czas", "Brak rodzica"]
selected = [100 * case["receipt"]["context_byte_reduction_fraction"] for case in report["cases"]]
dedup = [100 * (1-case["receipt"]["exact_frame_baseline_context_bytes"]/case["receipt"]["full_context_bytes"])
         for case in report["cases"]]
fig, axes = plt.subplots(1, 2, figsize=(14, 6), gridspec_kw={"width_ratios": [1.12, 1]})
y = np.arange(len(labels))
axes[0].barh(y-.19, selected, height=.36, color="#176b87", label="Selekcja predykcyjna")
axes[0].barh(y+.19, dedup, height=.36, color="#8a559e", label="Dokładna deduplikacja")
axes[0].set_yticks(y, labels)
axes[0].invert_yaxis()
axes[0].set_xlim(0, 100)
axes[0].set_xlabel("Redukcja bajtów względem pełnego kontekstu [%]")
axes[0].set_title("Rozmiar reprezentacji")
axes[0].legend(loc="center right", bbox_to_anchor=(.99, .30), fontsize=9)
colors = {"stable": "#176b87", "abrupt_change": "#e17c31", "changing_version": "#666666"}
names = {"stable": "Stały wzorzec", "abrupt_change": "Zmiana od zdarzenia 61", "changing_version": "Nowe wersje"}
for case in report["cases"]:
    if case["case"] in colors:
        bins = case["prediction_bins"]
        axes[1].plot([b["start_index"]+1 for b in bins], [100*b["match_rate_all_events"] for b in bins],
                     marker="o", color=colors[case["case"]], label=names[case["case"]])
axes[1].axvline(61, color="#999999", linestyle=":")
axes[1].set_ylim(-4, 105)
axes[1].set_xlabel("Początek bloku 10 zdarzeń w jednym oknie")
axes[1].set_ylabel("Trafne prognozy / wszystkie zdarzenia w bloku [%]")
axes[1].set_title("Uczenie powtórzeń w obrębie wywołania")
axes[1].legend(loc="center right", fontsize=9)
for ax in axes:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="x" if ax is axes[0] else "y", alpha=.15)
    ax.set_axisbelow(True)
fig.suptitle("Obecna percepcja: korzyści i granice — osiem jawnych prób rozwojowych", fontsize=15)
fig.text(.5, .015, "Rzeczywisty kod 0.1.2, syntetyczne zdarzenia, Docker. Bez wywołań LLM. Brak pamięci między wywołaniami.",
         ha="center", fontsize=10)
fig.tight_layout(rect=(0, .05, 1, .95))
fig.savefig(root / "perception-results.png", dpi=160, facecolor="white")
plt.close(fig)
