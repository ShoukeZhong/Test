"""觸控 → 9 維（touch_*）。不用模型，只有規則。

輸入：一串觸控取樣 (t 秒, x px, y px, kind)，kind ∈ down / move / up；
另外要一個 region_of(x, y, t) 告訴我們那一點摸到貓的哪裡（App 裡由骨架算；離線測試時自己給）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

import numpy as np

from .schema_v1 import DT, REGIONS


@dataclass
class TouchSample:
    t: float
    x: float
    y: float
    kind: str  # "down" | "move" | "up"


RegionFn = Callable[[float, float, float], Optional[str]]


def step_of(t: float) -> int:
    """t 秒落在第幾步；加一點點避免 0.6/0.1 = 5.999… 這種浮點誤差"""
    return int(math.floor(t / DT + 1e-9))


def encode_touch(samples: Sequence[TouchSample], n_steps: int, region_of: RegionFn,
                 px_per_world: float = 1.0, poke_max_s: float = 0.25, poke_max_px: float = 12.0,
                 move_min_px: float = 2.0) -> np.ndarray:
    """回傳 (n_steps, 9)。

    - 部位：這一步裡接觸最久的部位（one-hot）；沒摸就全 0。
    - 正在摸：這一步有接觸，而且手指移動超過 move_min_px。
    - 速度：這一步的路徑長 ÷ 接觸時間，換成世界單位再 ÷100，夾在 0–2.5。
    - 戳：這一步裡有一次「很短（< poke_max_s）、幾乎沒移動（< poke_max_px）」的接觸結束。
    """
    out = np.zeros((n_steps, 9), np.float32)
    dur = np.zeros((n_steps, len(REGIONS)))
    path = np.zeros(n_steps)
    contact = np.zeros(n_steps)
    down_t = down_x = down_y = None
    travel = 0.0
    prev: Optional[TouchSample] = None

    def add_interval(t0: float, t1: float, region: Optional[str], length: float) -> None:
        # 把一段接觸 [t0, t1) 分配到各步；路徑長按時間比例分
        if t1 <= t0:
            return
        k0, k1 = step_of(t0), int(math.ceil(t1 / DT - 1e-9))
        for k in range(max(k0, 0), min(k1, n_steps)):
            a, b = max(t0, k * DT), min(t1, (k + 1) * DT)
            if b <= a:
                continue
            frac = (b - a) / (t1 - t0)
            contact[k] += b - a
            path[k] += length * frac
            if region is not None:
                dur[k, REGIONS.index(region)] += b - a

    for s in sorted(samples, key=lambda s: s.t):
        if s.kind == "down":
            down_t, down_x, down_y, travel = s.t, s.x, s.y, 0.0
            prev = s
            continue
        if prev is None:
            continue
        seg = math.hypot(s.x - prev.x, s.y - prev.y)
        travel += seg
        add_interval(prev.t, s.t, region_of(prev.x, prev.y, prev.t), seg)
        if s.kind == "up":
            k = step_of(s.t)
            if 0 <= k < n_steps and down_t is not None:
                if s.t - down_t < poke_max_s and math.hypot(s.x - down_x, s.y - down_y) < poke_max_px \
                        and travel < poke_max_px and region_of(down_x, down_y, down_t) is not None:
                    out[k, 8] = 1
            prev = None
        else:
            prev = s

    for k in range(n_steps):
        if dur[k].max() > 0:
            out[k, int(dur[k].argmax())] = 1
            if path[k] >= move_min_px:
                out[k, 6] = 1
                speed_world = path[k] / max(contact[k], 1e-3) / px_per_world
                out[k, 7] = min(max(speed_world / 100, 0.0), 2.5)
    return out
