"""聲音 → 4 維（mic_on, sound_level, sound_loud_onset, voice_now）。

- 音量：這 0.1 秒內，每 20 ms 一格的 RMS 換成 dBFS，取最大；−60 到 0 dB 對到 0 到 1。
- 突然大聲：這一步的最大 dB 比前 1 秒（前 10 步）的中位數高 loud_db 以上，而且音量 ≥ loud_level。
- 有人在說話：說話偵測（VAD）每 32 ms 一個機率；這一步裡結束的那幾格取平均 ≥ 0.5。
  預設用 Silero VAD（pip install silero-vad；v6 起 MIT 授權〔本次對話中查證：官方 README 的授權連結〕，
  舊版和一些分支寫 CC BY-NC 4.0，所以要用新版）。沒有裝就全 0，並印出警告。
"""
from __future__ import annotations

import warnings
from typing import Callable, Optional

import numpy as np

from .schema_v1 import DT

SR = 16000
VAD_CHUNK = 512  # Silero 在 16 kHz 只吃 512 個樣本一格〔本次對話中查證：官方範例與套件原始碼〕

VadFn = Callable[[np.ndarray], np.ndarray]  # 整段音訊 → 每 512 樣本一格的說話機率


def silero_vad() -> Optional[VadFn]:
    try:
        import torch
        from silero_vad import load_silero_vad
    except Exception as e:  # noqa: BLE001
        warnings.warn(f"Silero VAD 無法載入（{e}）；voice_now 全部是 0")
        return None
    model = load_silero_vad()

    def run(wav: np.ndarray) -> np.ndarray:
        model.reset_states()
        n = len(wav) // VAD_CHUNK
        probs = np.zeros(n, np.float32)
        with torch.no_grad():
            for i in range(n):
                chunk = torch.from_numpy(wav[i * VAD_CHUNK:(i + 1) * VAD_CHUNK].astype(np.float32))
                probs[i] = float(model(chunk, SR).item())
        return probs

    return run


def encode_audio(wav: Optional[np.ndarray], n_steps: int, vad: Optional[VadFn] = None,
                 loud_db: float = 15.0, loud_level: float = 0.5, sub_ms: float = 20.0) -> np.ndarray:
    """wav：16 kHz 單聲道 float，範圍 −1..1；None = 麥克風關著（4 維全 0）。回傳 (n_steps, 4)。"""
    out = np.zeros((n_steps, 4), np.float32)
    if wav is None:
        return out
    wav = np.asarray(wav, np.float32)
    out[:, 0] = 1
    step = int(SR * DT)
    sub = int(SR * sub_ms / 1000)
    db = np.full(n_steps, -120.0)
    for k in range(n_steps):
        seg = wav[k * step:(k + 1) * step]
        if len(seg) == 0:
            continue
        m = len(seg) // sub
        frames = seg[: m * sub].reshape(m, sub) if m else seg[None, :]
        rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
        db[k] = float(np.max(20 * np.log10(np.maximum(rms, 1e-6))))
    out[:, 1] = np.clip((db + 60) / 60, 0, 1)
    for k in range(n_steps):
        ref = np.median(db[max(0, k - 10):k]) if k > 0 else db[k]
        out[k, 2] = float(db[k] - ref >= loud_db and out[k, 1] >= loud_level)
    if vad is not None:
        probs = vad(wav)
        ends = (np.arange(len(probs)) + 1) * VAD_CHUNK / SR  # 每一格結束的時間
        ks = np.floor(ends / DT - 1e-9).astype(int)
        for k in range(n_steps):
            p = probs[ks == k]
            out[k, 3] = float(len(p) > 0 and p.mean() >= 0.5)
    return out
