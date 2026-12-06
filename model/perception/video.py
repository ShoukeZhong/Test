"""前鏡頭 → 9 維（cam_on, cam_motion, cam_motion_burst, face_*, hand_*）。

- 動作量：64×64 灰階，前後兩張相減取平均（÷255），乘 motion_gain，夾在 0–1。
- 突然大動作：動作量比前 1 秒（前 10 步）的平均高 burst_thr 以上。
- 臉：臉部偵測模型分數 ≥ 0.5；位置 = 臉框中心相對畫面中心（−1..1）；大小 = 臉框寬 ÷ 畫面寬；
  有沒有看螢幕 = 1 − |鼻尖 − 兩眼中點|（水平）÷ 兩眼水平距離，夾在 0–1。
- 手：有沒有手；揮手 = 過去 1 秒內手腕左右換方向至少 2 次，而且幅度 ≥ 畫面寬 10%。
- 省電：先算便宜的動作量；動作量 ≥ gate 或距離上次跑模型 ≥ refresh_s 才跑臉／手模型，其餘時間沿用上次的結果。

臉、手模型由外面傳進來（face_fn / hand_fn），所以這個檔案不依賴 MediaPipe；
MediaPipe 的轉接在 mp_models.py，測試用假的偵測器。
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np


@dataclass
class FaceObs:
    score: float
    cx: float  # 臉框中心 x，0..1（影像座標，前鏡頭在 App 裡可能是鏡像）
    w: float  # 臉框寬 ÷ 畫面寬
    eye_a: tuple[float, float]  # 兩眼（順序不重要），0..1
    eye_b: tuple[float, float]
    nose: tuple[float, float]


FaceFn = Callable[[np.ndarray, int], Optional[FaceObs]]
HandFn = Callable[[np.ndarray, int], list]  # → 每隻手的手腕 x（0..1）


def gray64(frame: np.ndarray) -> np.ndarray:
    f = frame.astype(np.float32)
    g = f[..., 0] * 0.299 + f[..., 1] * 0.587 + f[..., 2] * 0.114 if f.ndim == 3 else f
    try:
        import cv2
        return cv2.resize(g, (64, 64), interpolation=cv2.INTER_AREA)
    except ImportError:
        ys = np.linspace(0, g.shape[0] - 1, 64).astype(int)
        xs = np.linspace(0, g.shape[1] - 1, 64).astype(int)
        return g[np.ix_(ys, xs)]


@dataclass
class VideoStats:
    steps: int = 0
    model_runs: int = 0
    face_ms: list = field(default_factory=list)
    hand_ms: list = field(default_factory=list)

    def summary(self) -> str:
        def ms(v):
            return f"{np.median(v):.1f} ms（慢的 10%：{np.percentile(v, 90):.1f}）" if v else "沒跑"
        rate = self.model_runs / max(self.steps, 1)
        return f"{self.steps} 步裡跑了 {self.model_runs} 次模型（{rate:.0%}）｜臉 {ms(self.face_ms)}｜手 {ms(self.hand_ms)}"


class VideoEncoder:
    def __init__(self, face_fn: Optional[FaceFn] = None, hand_fn: Optional[HandFn] = None,
                 motion_gain: float = 8.0, burst_thr: float = 0.15, gate: float = 0.02, refresh_s: float = 0.5,
                 wave_amp: float = 0.10, wave_turns: int = 2) -> None:
        self.face_fn, self.hand_fn = face_fn, hand_fn
        self.motion_gain, self.burst_thr, self.gate, self.refresh_s = motion_gain, burst_thr, gate, refresh_s
        self.wave_amp, self.wave_turns = wave_amp, wave_turns
        self.stats = VideoStats()
        self.reset()

    def reset(self) -> None:
        self._prev = None
        self._motions: deque[float] = deque(maxlen=10)
        self._last_run_ms = -10**9
        self._face: Optional[FaceObs] = None
        self._wrists: list = []
        self._wrist_hist: deque[tuple[int, float]] = deque()

    def step(self, frame: Optional[np.ndarray], t_ms: int) -> np.ndarray:
        """frame：這一步看到的最後一張 RGB uint8（H×W×3）；None = 鏡頭關著（9 維全 0）。t_ms 要遞增。"""
        out = np.zeros(9, np.float32)
        if frame is None:
            self.reset()
            return out
        self.stats.steps += 1
        out[0] = 1
        g = gray64(frame)
        motion = 0.0 if self._prev is None else float(np.mean(np.abs(g - self._prev)) / 255 * self.motion_gain)
        motion = min(max(motion, 0.0), 1.0)
        self._prev = g
        out[1] = motion
        if len(self._motions) >= 3 and motion - float(np.mean(self._motions)) > self.burst_thr:
            out[2] = 1
        self._motions.append(motion)

        if (self.face_fn or self.hand_fn) and (motion >= self.gate or t_ms - self._last_run_ms >= self.refresh_s * 1000):
            self._last_run_ms = t_ms
            self.stats.model_runs += 1
            if self.face_fn:
                t0 = time.perf_counter()
                self._face = self.face_fn(frame, t_ms)
                self.stats.face_ms.append((time.perf_counter() - t0) * 1000)
            if self.hand_fn:
                t0 = time.perf_counter()
                self._wrists = list(self.hand_fn(frame, t_ms))
                self.stats.hand_ms.append((time.perf_counter() - t0) * 1000)
                if self._wrists:
                    self._wrist_hist.append((t_ms, float(self._wrists[0])))
        while self._wrist_hist and t_ms - self._wrist_hist[0][0] > 1000:
            self._wrist_hist.popleft()

        f = self._face
        if f is not None and f.score >= 0.5:
            out[3] = 1
            out[4] = float(np.clip(2 * f.cx - 1, -1, 1))
            out[5] = float(np.clip(f.w, 0, 1))
            mid = (f.eye_a[0] + f.eye_b[0]) / 2
            eye_dx = abs(f.eye_a[0] - f.eye_b[0])
            out[6] = float(np.clip(1 - abs(f.nose[0] - mid) / max(eye_dx, 1e-3), 0, 1))
        if self._wrists:
            out[7] = 1
            out[8] = float(self._waving())
        return out

    def _waving(self) -> bool:
        xs = [x for _, x in self._wrist_hist]
        if len(xs) < 3 or max(xs) - min(xs) < self.wave_amp:
            return False
        turns, direction, anchor = 0, 0, xs[0]
        for x in xs[1:]:
            d = x - anchor
            if abs(d) < 0.02:  # 小於畫面寬 2% 的抖動不算換方向
                continue
            s = 1 if d > 0 else -1
            if direction and s != direction:
                turns += 1
            direction, anchor = s, x
        return turns >= self.wave_turns
