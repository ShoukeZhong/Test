"""訓練反應核心：python train.py --data data/phase0.npz --epochs 15"""
import argparse
import json
import os
import time

import numpy as np
import torch
from torch.nn import functional as Fn

from petmodel.net import ReactionCore
from petmodel.schema import F, INTENT_ZH, N_INTENTS


def pick_device(name: str) -> str:
    if name != "auto":
        return name
    return "cuda" if torch.cuda.is_available() else "cpu"


def batches(n: int, bs: int, rng: np.random.Generator | None):
    idx = rng.permutation(n) if rng is not None else np.arange(n)
    for i in range(0, n, bs):
        yield idx[i:i + bs]


def evaluate(model, X, y, fear, device, bs=64):
    model.eval()
    tot = correct = trans = trans_ok = 0
    fear_err = 0.0
    conf = np.zeros((N_INTENTS, N_INTENTS), np.int64)
    prev_col = F["prev_rest"]
    with torch.no_grad():
        for b in batches(len(X), bs, None):
            xb = torch.from_numpy(X[b].astype(np.float32)).to(device)
            yb = torch.from_numpy(y[b].astype(np.int64)).to(device)
            logits, fp, _ = model(xb)
            pred = logits.argmax(-1)
            prev = xb[..., prev_col:prev_col + N_INTENTS].argmax(-1)
            is_tr = yb != prev  # 這一步意圖有改變：真正考驗反應的地方
            tot += yb.numel()
            correct += (pred == yb).sum().item()
            trans += is_tr.sum().item()
            trans_ok += ((pred == yb) & is_tr).sum().item()
            fear_err += (fp - torch.from_numpy(fear[b].astype(np.float32)).to(device)).abs().sum().item()
            np.add.at(conf, (yb.flatten().cpu().numpy(), pred.flatten().cpu().numpy()), 1)
    return {"acc": correct / tot, "transition_acc": trans_ok / max(1, trans), "fear_mae": fear_err / tot}, conf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", nargs="+", default=["data/base.npz"], help="可以給多份；驗證集只從第一份切")
    ap.add_argument("--init", default=None, help="從這個模型接著練（DAgger 每一輪用）")
    ap.add_argument("--out", default="runs/r0")
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--fear-weight", type=float, default=5.0)
    ap.add_argument("--trans-weight", type=float, default=1.0,
                    help="意圖改變的那一步（和前一步的老師答案不同）以及之後 0.5 秒，交叉熵乘上這個權重；1 = 不加權")
    ap.add_argument("--device", default="auto", help="auto / cpu / cuda")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)
    device = pick_device(a.device)
    files = [np.load(p) for p in a.data]
    n_val = max(1, len(files[0]["X"]) // 10)  # 以「整段」切驗證集，避免同一段同時出現在兩邊
    Xv, yv, fv = (files[0][k][:n_val] for k in ("X", "y", "fear"))
    Xt = np.concatenate([files[0]["X"][n_val:]] + [f["X"] for f in files[1:]])
    yt = np.concatenate([files[0]["y"][n_val:]] + [f["y"] for f in files[1:]])
    ft = np.concatenate([files[0]["fear"][n_val:]] + [f["fear"] for f in files[1:]])

    if a.init:
        from petmodel.net import load
        model = load(a.init, device).train()
    else:
        model = ReactionCore(n_in=Xt.shape[-1], hidden=a.hidden).to(device)
    n_params = sum(p.numel() for p in model.parameters())
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=a.epochs)
    print(f"device={device} params={n_params:,} train={len(Xt)} val={len(Xv)} episodes x {Xt.shape[1]} steps")

    os.makedirs(a.out, exist_ok=True)
    hist = []
    for ep in range(1, a.epochs + 1):
        model.train()
        t0, loss_sum, nb = time.time(), 0.0, 0
        for b in batches(len(Xt), a.batch, rng):
            xb = torch.from_numpy(Xt[b].astype(np.float32)).to(device)
            yb = torch.from_numpy(yt[b].astype(np.int64)).to(device)
            fb = torch.from_numpy(ft[b].astype(np.float32)).to(device)
            logits, fp, _ = model(xb)
            ce = Fn.cross_entropy(logits.reshape(-1, N_INTENTS), yb.reshape(-1), reduction="none").view_as(yb).float()
            if a.trans_weight != 1.0:
                ch = torch.zeros_like(yb, dtype=torch.float32)
                ch[:, 1:] = (yb[:, 1:] != yb[:, :-1]).float()
                # 轉換點之後 5 步（0.5 秒）也加權：反應晚一兩步的錯誤也要算重
                near = Fn.max_pool1d(Fn.pad(ch.unsqueeze(1), (5, 0)), kernel_size=6, stride=1).squeeze(1)
                w = 1.0 + (a.trans_weight - 1.0) * near
                ce = ce * w / w.mean()
            loss = ce.mean() + a.fear_weight * Fn.mse_loss(fp, fb)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            loss_sum, nb = loss_sum + loss.item(), nb + 1
        sched.step()
        m, conf = evaluate(model, Xv, yv, fv, device)
        m.update(epoch=ep, loss=loss_sum / nb, sec=round(time.time() - t0, 1))
        hist.append(m)
        print(f"ep {ep:2d} loss {m['loss']:.4f} | val acc {m['acc']:.3f} transition_acc {m['transition_acc']:.3f} "
              f"fear_mae {m['fear_mae']:.3f} | {m['sec']}s")

    torch.save({"config": model.config, "state": model.state_dict()}, os.path.join(a.out, "model.pt"))
    recall = conf.diagonal() / np.maximum(conf.sum(1), 1)
    per_intent = {INTENT_ZH[i]: round(float(recall[i]), 3) for i in range(N_INTENTS)}
    with open(os.path.join(a.out, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump({"history": hist, "val_recall_per_intent": per_intent, "params": n_params}, f, ensure_ascii=False, indent=1)
    print("val recall per intent:", per_intent)
    print(f"saved {a.out}/model.pt")


if __name__ == "__main__":
    main()
