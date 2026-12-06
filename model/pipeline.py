"""一次跑完第 0 階段：老師資料 → 訓練 → DAgger 兩輪 → 行為測試。

python pipeline.py              # 自動選 GPU／CPU
python pipeline.py --rounds 0   # 只練老師資料，不做 DAgger（拿來比較）
"""
import argparse
import subprocess
import sys


def run(*args: str) -> None:
    print("\n$ python " + " ".join(args), flush=True)
    subprocess.run([sys.executable, *args], check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--finetune-epochs", type=int, default=6)
    ap.add_argument("--device", default="auto")
    a = ap.parse_args()
    dev = a.device
    if dev == "auto":
        import torch
        dev = "cuda" if torch.cuda.is_available() else "cpu"

    run("make_data.py", "--out", "data/base.npz", "--seed", "0")
    run("train.py", "--data", "data/base.npz", "--out", "runs/r0", "--epochs", str(a.epochs), "--device", dev)
    data = ["data/base.npz"]
    for r in range(1, a.rounds + 1):
        out = f"data/dagger{r}.npz"
        run("make_data.py", "--policy", f"runs/r{r - 1}/model.pt", "--seed", str(r), "--out", out, "--device", dev)
        data.append(out)
        run("train.py", "--data", *data, "--init", f"runs/r{r - 1}/model.pt", "--out", f"runs/r{r}",
            "--epochs", str(a.finetune_epochs), "--lr", "1e-3", "--device", dev)
    run("evaluate.py", "--ckpt", f"runs/r{a.rounds}/model.pt", "--device", dev)


if __name__ == "__main__":
    main()
