"""反應核心：小型 GRU。輸入每 0.1 秒的事件特徵，輸出意圖機率和害怕程度。"""
from __future__ import annotations

import torch
from torch import nn

from .schema import N_FEATURES, N_INTENTS


class ReactionCore(nn.Module):
    def __init__(self, n_in: int = N_FEATURES, embed: int = 64, hidden: int = 128) -> None:
        super().__init__()
        self.config = {"n_in": n_in, "embed": embed, "hidden": hidden}
        self.inp = nn.Sequential(nn.Linear(n_in, embed), nn.ReLU())
        self.gru = nn.GRU(embed, hidden, batch_first=True)
        self.intent = nn.Linear(hidden, N_INTENTS)
        self.fear = nn.Linear(hidden, 1)

    def forward(self, x: torch.Tensor, h: torch.Tensor | None = None):
        """x: [batch, time, n_in] → (意圖 logits [B,T,N], 害怕 [B,T], 隱藏狀態)"""
        o, h = self.gru(self.inp(x), h)
        return self.intent(o), torch.sigmoid(self.fear(o)).squeeze(-1), h


def load(path: str, device: str = "cpu") -> ReactionCore:
    ck = torch.load(path, map_location=device)
    m = ReactionCore(**ck["config"])
    m.load_state_dict(ck["state"])
    return m.to(device).eval()
