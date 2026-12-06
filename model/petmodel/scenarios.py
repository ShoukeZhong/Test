"""行為測試：同一個情境讓老師和模型各跑很多次，比較反應的比例。

這比「每一步猜對幾成」更能看出模型有沒有學到反應：老師本身有隨機性，
例如休息結束後要去探索還是理毛是抽籤決定的，那部分本來就不可能每步都猜對。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .schema import DT, I
from .teacher import Needs, Stim, Teacher, Traits


def stroke(region: str, speed: float) -> Callable[[int], Stim]:
    return lambda k: Stim(stroke_region=region, stroke_speed=speed)


def clap(level: float) -> Callable[[int], Stim]:
    return lambda k: Stim(loud_onset=k == 0, sound_level=level if k < 3 else 0.05)


def talk(seconds: float) -> Callable[[int], Stim]:
    return lambda k: Stim(voice_now=k * DT < seconds, sound_level=0.35 if k * DT < seconds else 0.05)


def nothing() -> Callable[[int], Stim]:
    return lambda k: Stim()


def frac(intent: str, start_s: float = 0.0):
    return lambda y: float(np.mean(y[int(start_s / DT):] == I[intent]))


def within(intents: tuple[str, ...], seconds: float):
    ids = [I[i] for i in intents]
    return lambda y: float(np.isin(y[: int(seconds / DT)], ids).any())


def first_time(intent: str):
    def f(y):
        hit = np.flatnonzero(y == I[intent])
        return float(hit[0] * DT) if len(hit) else float("nan")
    return f


def n_changes(y) -> float:
    return float((np.diff(y) != 0).sum())


@dataclass
class Scenario:
    name: str
    metric_name: str
    traits: Traits
    needs: Needs
    seconds: float
    stim: Callable[[int], Stim]
    metric: Callable[[np.ndarray], float]
    asleep: bool = False
    warmup: float = 2.0
    extra: list[tuple[str, Callable[[np.ndarray], float]]] = field(default_factory=list)


def T(act=0.5, soc=0.5, fear=0.5, imp=0.5) -> Traits:
    return Traits(act, soc, fear, imp)


SCENARIOS = [
    Scenario("親人的貓，慢慢摸臉頰 10 秒", "享受撫摸的時間比例", T(soc=0.85, fear=0.2), Needs(0.3, 0.3, 0.5),
             10, stroke("cheek", 40), frac("enjoy_pet", 0.5)),
    Scenario("膽小的貓，突然拍手", "1 秒內躲開的比例", T(fear=0.85), Needs(0.3, 0.3, 0.3),
             3, clap(0.9), within(("avoid",), 1.0)),
    Scenario("一般的貓，一直摸肚子 40 秒", "40 秒內拒絕的比例", T(soc=0.45, fear=0.3), Needs(0.3, 0.3, 0.3),
             40, stroke("belly", 40), within(("refuse",), 40),
             extra=[("第一次拒絕在第幾秒（平均）", first_time("refuse"))]),
    Scenario("高冷的貓，很快地亂摸背", "2 秒內拒絕的比例", T(soc=0.1), Needs(0.3, 0.3, 0.3),
             5, stroke("back", 160), within(("refuse",), 2.0)),
    Scenario("睡著的貓，被摸頭", "1 秒內對撫摸有反應的比例", T(soc=0.6), Needs(0.5, 0.2, 0.3),
             3, stroke("head", 40), within(("enjoy_pet", "annoyed", "refuse"), 1.0), asleep=True),
    Scenario("黏人的貓，叫牠 4 秒", "10 秒內靠近的比例", T(soc=0.9, act=0.4), Needs(0.2, 0.2, 0.7),
             10, talk(4), within(("approach",), 10)),
    Scenario("黏人的貓，不叫牠（對照組）", "10 秒內靠近的比例", T(soc=0.9, act=0.4), Needs(0.2, 0.2, 0.7),
             10, nothing(), within(("approach",), 10)),
    Scenario("一般的貓，沒人理牠 60 秒", "換了幾次意圖（平均）", T(), Needs(0.4, 0.5, 0.3),
             60, nothing(), n_changes),
]


def run_teacher(sc: Scenario, seeds: int) -> np.ndarray:
    warm, n = int(sc.warmup / DT), int(sc.seconds / DT)
    ys = np.zeros((seeds, n), np.int64)
    for s in range(seeds):
        t = Teacher(Traits(**vars(sc.traits)), random.Random(10_000 + s))
        t.needs = Needs(**vars(sc.needs))
        t.start_asleep() if sc.asleep else t._start("rest")
        for _ in range(warm):
            t.step(Stim())
        for k in range(n):
            ys[s, k] = t.step(sc.stim(k))[0]
    return ys


def run_model(sc: Scenario, model, seeds: int, device: str = "cpu", switch_min: float = 0.0,
              temperature: float = 1.0) -> np.ndarray:
    from .runtime import ModelPets  # 需要 PyTorch；只跑老師時不用裝

    warm, n = int(sc.warmup / DT), int(sc.seconds / DT)
    start = I["sleep"] if sc.asleep else I["rest"]
    pets = ModelPets(model, [sc.traits] * seeds, [sc.needs] * seeds, [start] * seeds, device=device, seed=20_000,
                     switch_min=switch_min, temperature=temperature)
    for _ in range(warm):
        pets.step([Stim()] * seeds)
    ys = np.zeros((seeds, n), np.int64)
    for k in range(n):
        ys[:, k] = pets.step([sc.stim(k)] * seeds)[0]
    return ys


def summarize(sc: Scenario, ys: np.ndarray) -> list[tuple[str, float]]:
    rows = [(sc.metric_name, float(np.nanmean([sc.metric(y) for y in ys])))]
    for name, f in sc.extra:
        rows.append((name, float(np.nanmean([f(y) for y in ys]))))
    return rows
