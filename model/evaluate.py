"""行為測試：python evaluate.py --ckpt runs/r2/model.pt"""
import argparse
import json
import os

from petmodel.net import load
from petmodel.scenarios import SCENARIOS, run_model, run_teacher, summarize


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="runs/r2/model.pt")
    ap.add_argument("--seeds", type=int, default=300, help="每個情境跑幾次")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--switch-min", type=float, default=0.0, help="換意圖的最低機率（0 = 每步純抽樣）；App 端用同一個值")
    ap.add_argument("--temperature", type=float, default=0.8, help="抽樣溫度；App 讀 reaction_core.json 的 temperature，要一致")
    ap.add_argument("--out", default=None, help="結果存哪；預設和模型同一個資料夾的 scenarios.json")
    a = ap.parse_args()
    model = load(a.ckpt, a.device)

    rows = []
    print("| 情境 | 指標 | 老師（規則） | 模型 |\n|---|---|---|---|")
    for sc in SCENARIOS:
        t = summarize(sc, run_teacher(sc, a.seeds))
        m = summarize(sc, run_model(sc, model, a.seeds, a.device, a.switch_min, a.temperature))
        for (name, tv), (_, mv) in zip(t, m):
            fmt = (lambda v: f"{v:.0%}") if name.endswith("比例") else (lambda v: f"{v:.1f}")
            print(f"| {sc.name} | {name} | {fmt(tv)} | {fmt(mv)} |")
            rows.append({"scenario": sc.name, "metric": name, "teacher": tv, "model": mv})
    out = a.out or os.path.join(os.path.dirname(a.ckpt), "scenarios.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
