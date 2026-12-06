"""把一段影片（含聲音）變成感知 v1 的 x_t（每 0.1 秒 22 維）。

    cd model
    python -m perception.encode clip.mp4 --face blaze_face_short_range.tflite --hand hand_landmarker.task --out clip_x.npz

影片：每一步用「這一步結束以前的最後一張畫面」（不偷看未來）。聲音：ffmpeg 轉成 16 kHz 單聲道。
觸控：影片裡沒有，可以給 App 匯出的觸控紀錄 JSON（[{"t":秒,"x":px,"y":px,"kind":"down|move|up","region":"back"|null}]）。
輸出：npz（X, names, dt）和同名 .csv。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from typing import Optional

import numpy as np

from .audio import SR, encode_audio, silero_vad
from .schema_v1 import DT, NAMES, SL_AUDIO, SL_TOUCH, SL_VIDEO
from .touch import TouchSample, encode_touch
from .video import VideoEncoder


def read_audio(path: str) -> Optional[np.ndarray]:
    """ffmpeg → float32 16 kHz 單聲道；沒有聲音軌就回傳 None。"""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    wav = np.frombuffer(raw, np.float32)
    return wav if len(wav) else None


def iter_steps(path: str, max_side: int = 640):
    """依序產生 (步數 k, 這一步的最後一張 RGB 畫面)。畫面長邊縮到 max_side（手機上也會先縮）。"""
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SystemExit(f"打不開影片：{path}")
    k, last = 0, None
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        while t >= (k + 1) * DT and last is not None:  # 這張已經屬於之後的步：先交出前一步
            yield k, last
            k += 1
        h, w = bgr.shape[:2]
        s = max_side / max(h, w)
        if s < 1:
            bgr = cv2.resize(bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        last = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    if last is not None:
        yield k, last
    cap.release()


def encode_file(path: str, face: Optional[str] = None, hand: Optional[str] = None, vad: bool = True,
                touch_json: Optional[str] = None, px_per_world: float = 1.0, **video_kw) -> tuple[np.ndarray, VideoEncoder]:
    face_fn = hand_fn = None
    if face or hand:
        from .mp_models import mediapipe_face, mediapipe_hand
        face_fn = mediapipe_face(face) if face else None
        hand_fn = mediapipe_hand(hand) if hand else None
    enc = VideoEncoder(face_fn, hand_fn, **video_kw)
    rows = []
    for k, frame in iter_steps(path):
        rows.append(enc.step(frame, int(round(k * DT * 1000))))
    n = len(rows)
    X = np.zeros((n, len(NAMES)), np.float32)
    X[:, SL_VIDEO] = np.stack(rows) if rows else 0
    X[:, SL_AUDIO] = encode_audio(read_audio(path), n, silero_vad() if vad else None)
    if touch_json:
        ev = json.load(open(touch_json, encoding="utf-8"))
        samples = [TouchSample(e["t"], e["x"], e["y"], e["kind"]) for e in ev]
        regions = {(round(e["t"], 3), e["x"], e["y"]): e.get("region") for e in ev}
        X[:, SL_TOUCH] = encode_touch(samples, n, lambda x, y, t: regions.get((round(t, 3), x, y)), px_per_world)
    return X, enc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--face", default=None, help="blaze_face_short_range.tflite 的路徑；不給就不跑臉")
    ap.add_argument("--hand", default=None, help="hand_landmarker.task 的路徑；不給就不跑手")
    ap.add_argument("--no-vad", action="store_true", help="不跑說話偵測（voice_now 全 0）")
    ap.add_argument("--touch", default=None, help="觸控紀錄 JSON")
    ap.add_argument("--motion-gain", type=float, default=8.0)
    ap.add_argument("--burst-thr", type=float, default=0.15)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    t0 = time.time()
    X, enc = encode_file(a.video, a.face, a.hand, not a.no_vad, a.touch,
                         motion_gain=a.motion_gain, burst_thr=a.burst_thr)
    out = a.out or a.video.rsplit(".", 1)[0] + "_x.npz"
    np.savez_compressed(out, X=X, names=np.array(NAMES), dt=DT)
    np.savetxt(out.replace(".npz", ".csv"), X, delimiter=",", fmt="%.3f", header=",".join(NAMES), comments="")
    print(f"{len(X)} 步（{len(X) * DT:.1f} 秒）→ {out}｜花了 {time.time() - t0:.1f} 秒")
    print("視覺：" + enc.stats.summary())
    for i, n in enumerate(NAMES):
        col = X[:, i]
        print(f"  {n:18s} 平均 {col.mean():.3f}  最大 {col.max():.3f}  非零 {np.mean(col != 0):.0%}")


if __name__ == "__main__":
    main()
