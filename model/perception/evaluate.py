"""拿自己標記的時間區間檢查感知層的輸出。

標記檔（CSV，第一行是欄名）：start,end,name
    1.2,1.4,sound_loud_onset
    3.0,6.5,voice_now
    0,12,face_present
name 是感知 v1 的欄名（只看 0/1 的欄位）。沒標到的時間 = 沒有。

    python -m perception.evaluate clip_x.npz labels.csv

印出：
- 逐步：準確率、精確率、召回率（每 0.1 秒一格比）
- 事件：標記的區間有沒有被抓到（容許前後 tol 秒）、輸出的每一段有沒有對到標記
"""
from __future__ import annotations

import argparse
import csv

import numpy as np

from .schema_v1 import DT, IDX, RANGES


def runs(b: np.ndarray) -> list[tuple[int, int]]:
    """連續為 1 的區段 [開始, 結束)"""
    d = np.diff(np.concatenate([[0], b.astype(int), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def score(X: np.ndarray, labels: list[tuple[float, float, str]], tol: float = 0.3) -> list[dict]:
    n = len(X)
    rows = []
    for name in sorted({l[2] for l in labels}):
        if name not in IDX or RANGES[name] != (0.0, 1.0):
            raise SystemExit(f"不認得的欄位：{name}")
        pred = X[:, IDX[name]] >= 0.5
        truth = np.zeros(n, bool)
        spans = [(s, e) for s, e, nm in labels if nm == name]
        for s, e in spans:
            truth[int(s / DT):max(int(np.ceil(e / DT)), int(s / DT) + 1)] = True
        tp, fp, fn = int(np.sum(pred & truth)), int(np.sum(pred & ~truth)), int(np.sum(~pred & truth))
        pad = int(round(tol / DT))
        hit = sum(pred[max(0, int(s / DT) - pad):int(np.ceil(e / DT)) + pad].any() for s, e in spans)
        truth_pad = np.zeros(n, bool)
        for s, e in spans:
            truth_pad[max(0, int(s / DT) - pad):int(np.ceil(e / DT)) + pad] = True
        pr = runs(pred)
        good = sum(truth_pad[a:b].any() for a, b in pr)
        rows.append({
            "name": name, "acc": float(np.mean(pred == truth)),
            "precision": tp / max(tp + fp, 1), "recall": tp / max(tp + fn, 1),
            "events": len(spans), "events_found": hit, "pred_runs": len(pr), "pred_runs_ok": good,
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("x_npz")
    ap.add_argument("labels_csv")
    ap.add_argument("--tol", type=float, default=0.3, help="事件比對容許的前後秒數")
    a = ap.parse_args()
    X = np.load(a.x_npz)["X"]
    with open(a.labels_csv, encoding="utf-8") as f:
        labels = [(float(r["start"]), float(r["end"]), r["name"].strip()) for r in csv.DictReader(f)]
    print("| 欄位 | 逐步準確率 | 精確率 | 召回率 | 標記事件抓到 | 輸出段落對到 |\n|---|---|---|---|---|---|")
    for r in score(X, labels, a.tol):
        print(f"| {r['name']} | {r['acc']:.0%} | {r['precision']:.0%} | {r['recall']:.0%} | "
              f"{r['events_found']}/{r['events']} | {r['pred_runs_ok']}/{r['pred_runs']} |")


if __name__ == "__main__":
    main()
