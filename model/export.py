"""把反應核心匯出給 App（Dart 端直接做前向計算，不需要任何推論套件）。

python export.py --ckpt runs/r2/model.pt

產生：
  ../assets/models/reaction_core.json   形狀、欄位順序、意圖清單
  ../assets/models/reaction_core.bin    float32（little-endian）權重，依 json 的 offset 排
  ../test/fixtures/reaction_core_golden.json  一段固定輸入與 PyTorch 的輸出，Dart 測試拿來比對
"""
import argparse
import hashlib
import json
import os

import numpy as np
import torch

from petmodel.data import run_episode
from petmodel.net import load
from petmodel.schema import DT, FEATURES, INTENT_IDS

ORDER = [
    "inp.0.weight", "inp.0.bias",
    "gru.weight_ih_l0", "gru.weight_hh_l0", "gru.bias_ih_l0", "gru.bias_hh_l0",
    "intent.weight", "intent.bias", "fear.weight", "fear.bias",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="runs/r2/model.pt")
    ap.add_argument("--out", default="../assets/models")
    ap.add_argument("--golden", default="../test/fixtures/reaction_core_golden.json")
    ap.add_argument("--golden-steps", type=int, default=120)
    ap.add_argument("--temperature", type=float, default=0.8,
                    help="App 抽意圖時的溫度（evaluate.py 用同一個值量出來的結果才算數）")
    a = ap.parse_args()

    model = load(a.ckpt)
    sd = model.state_dict()
    tensors, parts, off = {}, [], 0
    for k in ORDER:
        arr = sd[k].detach().float().cpu().numpy().astype("<f4")
        tensors[k] = {"shape": list(arr.shape), "offset": off}
        parts.append(arr.ravel())
        off += arr.size
    blob = np.concatenate(parts).astype("<f4")
    os.makedirs(a.out, exist_ok=True)
    bin_path = os.path.join(a.out, "reaction_core.bin")
    blob.tofile(bin_path)
    manifest = {
        "format": "pet-reaction-core",
        "version": 1,
        "schema": "phase0-33",  # 輸入是 v0.3 的感測（觸控 9、聲音 4、鏡頭 3）＋身體 3＋個性 4＋上一步意圖 10
        "dt": DT,
        "temperature": a.temperature,
        "features": FEATURES,
        "intents": INTENT_IDS,
        "embed": model.config["embed"],
        "hidden": model.config["hidden"],
        "count": int(blob.size),
        "sha256": hashlib.sha256(blob.tobytes()).hexdigest(),
        "source": os.path.basename(os.path.dirname(os.path.abspath(a.ckpt))),
        "tensors": tensors,
    }
    with open(os.path.join(a.out, "reaction_core.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    # 固定輸入（老師跑一段）→ PyTorch 輸出，給 Dart 的單元測試比對
    X, _, _ = run_episode(424242, a.golden_steps)
    with torch.no_grad():
        logits, fear, _ = model(torch.from_numpy(X).unsqueeze(0))
    os.makedirs(os.path.dirname(a.golden), exist_ok=True)
    with open(a.golden, "w", encoding="utf-8") as f:
        json.dump({
            "x": X.tolist(),
            "logits": logits[0].numpy().astype(float).round(6).tolist(),
            "fear": fear[0].numpy().astype(float).round(6).tolist(),
        }, f)
    print(f"exported {blob.size:,} floats ({blob.nbytes / 1024:.0f} KB) from {a.ckpt} -> {a.out}; golden {a.golden_steps} steps")


if __name__ == "__main__":
    main()
