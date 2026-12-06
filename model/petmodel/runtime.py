"""使用時的組合：身體狀態模組（規則）＋ 反應核心（學到的）串成迴圈。

模型的輸出會接回自己的輸入（上一步的意圖），身體狀態也依模型選的意圖更新。
之後搬到手機上就是同一個迴圈。
"""
from __future__ import annotations

import numpy as np
import torch

from .data import features
from .schema import DT, I, N_FEATURES
from .teacher import Needs, Stim, Traits


class BodyNeeds:
    """疲勞、無聊、寂寞：慢慢變的身體狀態，照 v0.3 規則算（不學）。害怕不在這裡，由模型自己推。"""

    def __init__(self, traits: Traits, needs: Needs) -> None:
        self.traits = traits
        self.n = Needs(needs.fatigue, needs.boredom, needs.loneliness, 0.0)

    def update(self, intent: int) -> None:
        load = 1.0 if intent == I["avoid"] else 0.3 if intent == I["explore"] else 0.0
        self.n.tick(DT, self.traits, asleep=intent == I["sleep"], load=load)
        if intent == I["explore"]:
            self.n.boredom = max(0.0, self.n.boredom - DT * 0.004)
        elif intent == I["approach"]:
            self.n.loneliness = max(0.0, self.n.loneliness - DT * 0.004)
        elif intent == I["enjoy_pet"]:
            self.n.loneliness = max(0.0, self.n.loneliness - DT * 0.02)


def sticky(cand: np.ndarray, p: np.ndarray, prev: np.ndarray, switch_min: float) -> np.ndarray:
    """每 0.1 秒重抽一次，小機率的意圖累積起來會一直亂換。抽到別的意圖時，
    它的機率要 ≥ switch_min 才換；目前的意圖機率已經掉到 switch_min/4 以下就一定換。
    switch_min = 0 就是純抽樣。實驗用：會把閒著時自己換事做的機會一起壓掉，App 目前沒用。"""
    if switch_min <= 0:
        return cand
    rows = np.arange(len(cand))
    keep = (cand != prev) & (p[rows, cand] < switch_min) & (p[rows, prev] >= switch_min / 4)
    return np.where(keep, prev, cand)


class ModelPets:
    """同時跑 B 隻寵物（批次），每隻有自己的個性、身體狀態和隱藏狀態。"""

    def __init__(self, model, traits: list[Traits], needs: list[Needs], start: list[int],
                 device: str = "cpu", temperature: float = 1.0, seed: int = 0, switch_min: float = 0.0) -> None:
        self.model, self.device, self.temperature = model, device, temperature
        self.switch_min = switch_min
        self.bodies = [BodyNeeds(t, n) for t, n in zip(traits, needs)]
        self.prev = list(start)
        self.h = None
        self.x = np.zeros((len(traits), 1, N_FEATURES), np.float32)
        self.gen = torch.Generator(device="cpu").manual_seed(seed)

    @torch.no_grad()
    def step(self, stims: list[Stim]) -> tuple[np.ndarray, np.ndarray]:
        for b, (body, s) in enumerate(zip(self.bodies, stims)):
            features(s, body.n, body.traits, self.prev[b], self.x[b, 0])
        logits, fear, self.h = self.model(torch.from_numpy(self.x).to(self.device), self.h)
        p = torch.softmax(logits[:, 0].float().cpu() / self.temperature, -1)
        intents = torch.multinomial(p, 1, generator=self.gen)[:, 0].numpy()
        intents = sticky(intents, p.numpy(), np.asarray(self.prev), self.switch_min)
        for b, body in enumerate(self.bodies):
            body.update(int(intents[b]))
        self.prev = intents.tolist()
        return intents, fear[:, 0].cpu().numpy()
