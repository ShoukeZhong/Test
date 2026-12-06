"""把（主人刺激, 老師反應）轉成反應核心的訓練資料。"""
from __future__ import annotations

import random
from multiprocessing import Pool

import numpy as np

from .owner import random_owner
from .schema import F, INTENT_IDS, N_FEATURES, REGIONS
from .teacher import Needs, Stim, Teacher, Traits


def features(s: Stim, needs: Needs, traits: Traits, prev_intent: int, out: np.ndarray | None = None) -> np.ndarray:
    """一步的輸入特徵；順序見 schema.FEATURES。害怕程度不放進來：那是模型要自己推的。"""
    x = np.zeros(N_FEATURES, np.float32) if out is None else out
    x[:] = 0
    if s.stroke_region is not None:
        x[F["touch_" + s.stroke_region]] = 1
        x[F["touch_stroking"]] = 1
        x[F["touch_speed"]] = min(s.stroke_speed / 100.0, 2.5)
    x[F["touch_poke"]] = s.poke
    x[F["mic_on"]] = s.mic_on
    x[F["sound_level"]] = s.sound_level
    x[F["sound_loud_onset"]] = s.loud_onset
    x[F["voice_now"]] = s.voice_now
    x[F["cam_on"]] = s.cam_on
    x[F["cam_motion"]] = s.motion
    x[F["cam_motion_burst"]] = s.motion_burst
    x[F["need_fatigue"]] = needs.fatigue
    x[F["need_boredom"]] = needs.boredom
    x[F["need_loneliness"]] = needs.loneliness
    x[F["trait_activity"]: F["trait_activity"] + 4] = traits.as_list()
    x[F["prev_rest"] + prev_intent] = 1
    return x


def random_start(rng: random.Random) -> Teacher:
    """隨機個性、隨機身體狀態，讓資料涵蓋各種情況（不用真的模擬好幾小時）。"""
    t = Teacher(Traits.random(rng), rng)
    # 害怕從 0 開始（同 Dart 版）：之後的害怕全由看得到的事件造成，模型才推得出來
    t.needs = Needs(fatigue=rng.random(), boredom=rng.random(), loneliness=rng.random(), fear=0.0)
    t.loco.x = rng.uniform(t.loco.min_x, t.loco.max_x)
    if t.needs.fatigue > 0.4 and rng.random() < 0.3:
        t.start_asleep()
    else:
        t._choose()
    return t


def run_episode(seed: int, steps: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = random.Random(seed)
    teacher = random_start(rng)
    stims = random_owner(rng, steps)
    X = np.zeros((steps, N_FEATURES), np.float32)
    y = np.zeros(steps, np.int64)
    fear = np.zeros(steps, np.float32)
    prev = teacher.intent()
    for k, s in enumerate(stims):
        features(s, teacher.needs, teacher.traits, prev, X[k])  # 用這一步開始前的身體狀態
        y[k], fear[k] = teacher.step(s)
        prev = int(y[k])
    return X, y, fear


INTENT_TO_ACT = {"avoid": "startle", "approach": "affection", "enjoy_pet": "petted", "annoyed": "petted", "refuse": "petted"}


def force_intent(t: Teacher, intent: int) -> None:
    """讓老師「跟著模型走」：模型選了和老師不同的意圖時，把老師切到那個行為，從那裡繼續。"""
    key = INTENT_IDS[intent]
    act = INTENT_TO_ACT.get(key, key)
    if act != t.act:
        t._start(act)
    if act == "petted":
        t.pet_branch = key


def run_episodes_dagger(model, seeds: list[int], steps: int, beta: float, device: str = "cpu"):
    """DAgger：由模型決定實際走哪條路，但每一步都記下「老師在這個狀態會怎麼做」當答案。

    這樣模型會看到自己犯錯後的狀態，並學會從那裡回到正軌。
    beta = 每一步改由老師決定的機率（0 = 全由模型走）。
    """
    import torch

    B = len(seeds)
    rngs = [random.Random(s) for s in seeds]
    coins = [random.Random(s + 7) for s in seeds]
    teachers = [random_start(r) for r in rngs]
    stims = [random_owner(r, steps) for r in rngs]
    X = np.zeros((B, steps, N_FEATURES), np.float32)
    y = np.zeros((B, steps), np.int64)
    fear = np.zeros((B, steps), np.float32)
    prev = [t.intent() for t in teachers]
    gen = torch.Generator().manual_seed(seeds[0])
    h = None
    with torch.no_grad():
        for k in range(steps):
            for b, t in enumerate(teachers):
                features(stims[b][k], t.needs, t.traits, prev[b], X[b, k])
            logits, _, h = model(torch.from_numpy(X[:, k:k + 1]).to(device), h)
            sample = torch.multinomial(torch.softmax(logits[:, 0].float().cpu(), -1), 1, generator=gen)[:, 0].tolist()
            for b, t in enumerate(teachers):
                y[b, k], fear[b, k] = t.step(stims[b][k])
                done = int(y[b, k]) if coins[b].random() < beta else sample[b]
                if done != y[b, k]:
                    force_intent(t, done)
                prev[b] = done
    return X, y, fear


def make_dataset_dagger(model, episodes: int, steps: int, seed: int, beta: float, device: str = "cpu", batch: int = 250):
    seeds = [seed * 1_000_003 + e for e in range(episodes)]
    parts = [run_episodes_dagger(model, seeds[i:i + batch], steps, beta, device) for i in range(0, episodes, batch)]
    X, y, fear = (np.concatenate(p) for p in zip(*parts))
    return X.astype(np.float16), y.astype(np.int8), fear.astype(np.float16)


def _job(args: tuple[int, int]):
    return run_episode(*args)


def make_dataset(episodes: int, steps: int, seed: int = 0, workers: int = 1):
    jobs = [(seed * 1_000_003 + e, steps) for e in range(episodes)]
    if workers > 1:
        with Pool(workers) as p:
            res = p.map(_job, jobs, chunksize=8)
    else:
        res = [_job(j) for j in jobs]
    X = np.stack([r[0] for r in res]).astype(np.float16)  # 存檔用 float16，讀進來再轉 float32
    y = np.stack([r[1] for r in res]).astype(np.int8)
    fear = np.stack([r[2] for r in res]).astype(np.float16)
    return X, y, fear


assert len(REGIONS) == 6
