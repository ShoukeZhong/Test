"""模擬主人：隨機產生一段「主人做了什麼」的刺激序列（第 0 階段用）。

之後換成真實資料時，這裡會改成從紀錄 App 的時間戳記轉出同樣的 Stim 序列。
"""
from __future__ import annotations

import math
import random

from .schema import DT
from .teacher import Stim

REGION_W = {"cheek": 0.2, "head": 0.25, "back": 0.3, "belly": 0.12, "tail": 0.07, "legs": 0.06}
KIND_W = {"idle": 0.30, "stroke": 0.30, "poke": 0.10, "clap": 0.08, "talk": 0.12, "wave": 0.10}


def _pick(rng: random.Random, w: dict[str, float]) -> str:
    return rng.choices(list(w), weights=list(w.values()))[0]


def _secs(s: float) -> int:
    return max(1, round(s / DT))


def random_owner(rng: random.Random, steps: int) -> list[Stim]:
    mic_on = rng.random() < 0.85
    cam_on = rng.random() < 0.8
    out = [Stim(mic_on=mic_on, cam_on=cam_on) for _ in range(steps)]
    i = _secs(rng.uniform(0, 5))
    while i < steps:
        kind = _pick(rng, KIND_W)
        if kind == "idle":
            n = _secs(rng.uniform(2, 20))
        elif kind == "stroke":
            region = _pick(rng, REGION_W)
            band = rng.choices([(1, 6), (15, 65), (80, 220)], weights=[0.1, 0.7, 0.2])[0]
            speed = rng.uniform(*band)
            n = _secs(min(60.0, max(0.5, math.exp(rng.gauss(math.log(6), 0.9)))))
            talking = rng.random() < 0.2
            gap = 0
            for k in range(i, min(steps, i + n)):
                if gap > 0:  # 手指偶爾離開一下
                    gap -= 1
                    continue
                if rng.random() < 0.05:
                    gap = rng.randint(1, 3)
                out[k].stroke_region = region
                out[k].stroke_speed = max(0.0, speed * rng.uniform(0.8, 1.2))
                out[k].voice_now = talking
        elif kind == "poke":
            k, n = i, 0
            for _ in range(rng.randint(1, 3)):
                if k < steps:
                    out[k].poke = True
                gap = _secs(rng.uniform(0.3, 1.5))
                k, n = k + gap, n + gap
        elif kind == "clap":
            level = rng.uniform(0.4, 1.0)
            out[i].loud_onset = True
            for k in range(i, min(steps, i + 3)):
                out[k].sound_level = level
            n = _secs(rng.uniform(1, 4))
        elif kind == "talk":
            n = _secs(rng.uniform(1, 8))
            for k in range(i, min(steps, i + n)):
                out[k].voice_now = True
        else:  # wave：鏡頭前揮手、走動
            n = _secs(rng.uniform(1, 8))
            level = rng.uniform(0.1, 0.7)
            x = rng.random()
            if rng.random() < 0.25:
                out[i].motion_burst = True
            for k in range(i, min(steps, i + n)):
                x = min(1.0, max(0.0, x + rng.gauss(0, 0.05)))
                out[k].motion = level * rng.uniform(0.7, 1.0)
                out[k].motion_x = x
        i += n
    for s in out:  # 背景噪音；關掉的感測器全部歸零
        s.sound_level = max(s.sound_level, 0.3 if s.voice_now else rng.uniform(0, 0.15))
        if s.motion == 0:
            s.motion = rng.uniform(0, 0.04)
        if not mic_on:
            s.sound_level, s.loud_onset, s.voice_now = 0.0, False, False
        if not cam_on:
            s.motion, s.motion_burst = 0.0, False
    return out
