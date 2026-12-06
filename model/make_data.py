"""產生第 0 階段的合成配對資料。

只用老師：        python make_data.py --out data/base.npz
DAgger（模型開車）：python make_data.py --policy runs/r0/model.pt --seed 1 --out data/dagger1.npz
"""
import argparse
import os
import time

import numpy as np

from petmodel.data import make_dataset, make_dataset_dagger
from petmodel.schema import DT, FEATURES, INTENT_IDS


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=2000)
    ap.add_argument("--steps", type=int, default=1200, help="每段步數；1 步 = 0.1 秒")
    ap.add_argument("--seed", type=int, default=0, help="每份資料用不同的 seed，主人行為才不會重複")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--policy", default=None, help="DAgger：用這個模型決定實際走哪條路")
    ap.add_argument("--beta", type=float, default=0.0, help="DAgger：每一步改由老師決定的機率")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--out", default="data/base.npz")
    a = ap.parse_args()
    t0 = time.time()
    if a.policy:
        from petmodel.net import load
        X, y, fear = make_dataset_dagger(load(a.policy, a.device), a.episodes, a.steps, a.seed, a.beta, a.device)
    else:
        X, y, fear = make_dataset(a.episodes, a.steps, a.seed, a.workers)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    np.savez_compressed(a.out, X=X, y=y, fear=fear, features=np.array(FEATURES), intents=np.array(INTENT_IDS), dt=DT)
    hours = a.episodes * a.steps * DT / 3600
    print(f"saved {a.out}: X{X.shape} ({hours:.1f} h of interaction) in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
