"""老師：把 v0.3 的規則（lib/sim/brain.dart、needs.dart、motor.dart）搬到 Python。

只保留目前的輸入：觸控（摸、戳）、聲音、鏡頭。
拿掉：追手指（hunt）、抱起（held）、落地（land），因為這些輸入先不做。
每一步輸出 (意圖, 害怕程度)，用來產生反應核心的訓練資料。

和 Dart 版的差別：
- Dart 每幀約 1/60 秒；這裡每步 0.1 秒。「每幀有 p 的機率」的規則，換成每步 1-(1-p)^6。
- 「被摸」這個行為依 Dart 的三個分支拆成 享受撫摸／不耐煩／拒絕 三個意圖。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .schema import DT, I, REGIONS

K_HOUR = 3600.0
SLEEP_FRACTION = 0.58  # cat.dart
WALK, RUN = 18.0, 60.0  # cat.dart
FRAMES_PER_STEP = DT * 60.0

CAT_LIKE = {"cheek": 1.0, "head": 0.9, "back": 0.6, "belly": 0.1, "tail": 0.0, "legs": 0.2}


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def per_step(p_frame: float) -> float:
    """Dart 每幀的機率 → 每 0.1 秒一步的機率。"""
    return 1.0 - (1.0 - p_frame) ** FRAMES_PER_STEP


@dataclass
class Traits:
    activity: float = 0.45
    sociability: float = 0.45
    fearfulness: float = 0.45
    impulsiveness: float = 0.5

    @staticmethod
    def random(rng: random.Random) -> "Traits":
        return Traits(*(round(rng.uniform(0.05, 0.95), 2) for _ in range(4)))

    def as_list(self) -> list[float]:
        return [self.activity, self.sociability, self.fearfulness, self.impulsiveness]


@dataclass
class Needs:
    fatigue: float = 0.4
    boredom: float = 0.3
    loneliness: float = 0.3
    fear: float = 0.0

    def tick(self, dt: float, t: Traits, asleep: bool, load: float) -> None:
        recover = 1 / (2.5 * K_HOUR) * (0.75 + 0.5 * t.activity)
        if asleep:
            self.fatigue -= dt * recover
        else:
            f = SLEEP_FRACTION
            self.fatigue += dt * recover * f / (1 - f) * (0.85 + 0.3 * (1 - t.activity)) * (1 + 2 * load)
            self.boredom += dt / (3 * K_HOUR) * (0.6 + 0.8 * t.activity)
        self.loneliness += dt / (5 * K_HOUR) * (0.5 + t.sociability)
        self.fear *= math.exp(-dt / 45)
        self.fatigue = clamp(self.fatigue, 0, 1)
        self.boredom = clamp(self.boredom, 0, 1)
        self.loneliness = clamp(self.loneliness, 0, 1)
        self.fear = clamp(self.fear, 0, 1)


@dataclass
class Stim:
    """一步的刺激。欄位意思同 lib/sim/stimuli.dart。"""
    mic_on: bool = True
    sound_level: float = 0.0
    loud_onset: bool = False
    voice_now: bool = False
    cam_on: bool = True
    motion: float = 0.0
    motion_x: float = 0.5
    motion_burst: bool = False
    stroke_region: str | None = None  # 這一步正在摸的部位；沒摸 = None
    stroke_speed: float = 0.0  # 世界單位／秒
    poke: bool = False


class Loco:
    """motor.dart 的 Locomotion：一維位置，有加減速。"""

    def __init__(self, x: float = 80.0) -> None:
        self.x, self.vx, self.min_x, self.max_x = x, 0.0, 20.0, 140.0

    def arrived(self, tx: float) -> bool:
        return abs(self.x - tx) < 1.2 and abs(self.vx) < 3

    def update(self, dt: float, target: float | None, speed: float) -> None:
        desired = 0.0
        if target is not None:
            dx = clamp(target, self.min_x, self.max_x) - self.x
            if abs(dx) > 0.4:
                desired = math.copysign(min(speed, math.sqrt(2 * 90.0 * abs(dx))), dx)
        if self.vx != 0 and desired != 0 and (self.vx > 0) != (desired > 0):
            desired *= 0.2
        braking = abs(desired) < abs(self.vx) or (desired != 0 and self.vx != 0 and (desired > 0) != (self.vx > 0))
        max_dv = (70.0 * 1.6 if braking else 70.0) * dt
        self.vx += clamp(desired - self.vx, -max_dv, max_dv)
        self.x += self.vx * dt
        if (self.x <= self.min_x and self.vx < 0) or (self.x >= self.max_x and self.vx > 0):
            self.vx = 0.0


@dataclass
class Teacher:
    traits: Traits
    rng: random.Random
    needs: Needs = field(default_factory=Needs)
    loco: Loco = field(default_factory=Loco)
    act: str = "rest"
    t: float = 0.0
    phase: int = 0
    phase_t: float = 0.0
    dur: float = 6.0
    tx: float = 50.0
    legs: int = 0
    overstim: float = 0.0
    motion_quiet: float = 0.0
    voice_seconds: float = 0.0
    since_stroke: float = 99.0
    last_region: str | None = None
    last_speed: float = 0.0
    pet_branch: str = "enjoy_pet"
    _target: float | None = None
    _speed: float = WALK

    # ---------- 外部介面 ----------
    @property
    def asleep(self) -> bool:
        return self.act == "sleep" and self.phase == 1

    @property
    def load(self) -> float:
        return {"startle": 1.0, "explore": 0.3}.get(self.act, 0.0)

    def intent(self) -> int:
        a = self.act
        if a == "petted":
            return I[self.pet_branch]
        return I[{"startle": "avoid", "affection": "approach"}.get(a, a)]

    def start_asleep(self) -> None:
        self._start("sleep")
        self.phase = 1

    def step(self, s: Stim) -> tuple[int, float]:
        """Simulator.step 的順序：needs → 計時 → 大腦 → 移動。回傳 (意圖 id, 害怕程度)。"""
        dt = DT
        self.needs.tick(dt, self.traits, self.asleep, self.load)
        # 觸控：overlay 摸到時把 sinceStroke 歸零，部位留著
        self.since_stroke += dt
        if s.stroke_region is not None:
            self.since_stroke = dt
            self.last_region = s.stroke_region
            self.last_speed = 0.7 * self.last_speed + 0.3 * s.stroke_speed
        # 聲音：持續像說話的秒數，安靜時以兩倍速度減少（mic_sensor.dart）
        self.voice_seconds = self.voice_seconds + dt if s.voice_now else max(0.0, self.voice_seconds - 2 * dt)

        self.t += dt
        self.phase_t += dt
        if self.act != "petted":
            self.overstim = max(0.0, self.overstim - dt / 40)
        self._reactive(s)
        self._target, self._speed = None, WALK
        getattr(self, "_" + self.act)(dt, s)
        self.loco.update(dt, self._target, self._speed)
        return self.intent(), self.needs.fear

    # ---------- 反射：刺激打斷目前的行為 ----------
    def _reactive(self, s: Stim) -> None:
        n, tr, rng = self.needs, self.traits, self.rng
        awake = not self.asleep
        if s.loud_onset:
            n.fear = clamp(n.fear + 0.2 + 0.6 * tr.fearfulness * clamp(s.sound_level, 0.4, 1.0), 0, 1)
            if self.asleep and s.sound_level < 0.5 and rng.random() < 0.5:
                pass  # 睡熟了，只動動耳朵
            elif n.fear > 0.35:
                return self._start("startle")
        if awake and s.motion_burst:
            n.fear = clamp(n.fear + 0.15 * tr.fearfulness, 0, 1)
            if n.fear > 0.5:
                return self._start("startle")
        if self.last_region is not None and self.since_stroke < 0.25 and self.act != "petted":
            if not (self.act == "startle" and n.fear > 0.5):
                return self._start("petted")
        if s.poke and self.act != "petted":
            n.fear = clamp(n.fear + 0.08 + 0.15 * tr.fearfulness, 0, 1)
            if self.asleep:
                self.phase, self.phase_t = 2, 0.0  # 醒來
                return
        if not awake or self.act in ("startle", "petted"):
            return
        idle = self.act in ("rest", "explore", "groom")
        if s.cam_on and s.motion > 0.08 and idle and rng.random() < per_step(0.02 + 0.03 * tr.impulsiveness):
            return self._start("watch")
        if self.voice_seconds > 0.6 and idle and rng.random() < per_step(0.01 + 0.04 * tr.sociability):
            return self._start("affection")

    # ---------- 選下一個行為：效用 + softmax 抽樣 ----------
    def _choose(self) -> None:
        n, t = self.needs, self.traits
        u = {
            "rest": 0.14,
            "sleep": n.fatigue ** 1.6 * (1.4 - 0.6 * t.activity),
            "explore": n.boredom * (0.2 + 0.7 * t.impulsiveness) * (1 - 0.5 * n.fatigue) + 0.04,
            "affection": n.loneliness * (0.15 + 1.0 * t.sociability),
            "groom": 0.06 + 0.1 * (1 - t.activity) + 0.3 * n.fear * (1 - t.fearfulness),
        }
        keys = [k for k, v in u.items() if v > 0]
        temp = 0.06 + 0.10 * t.impulsiveness
        m = max(u[k] for k in keys)
        w = [math.exp((u[k] - m) / temp) for k in keys]
        r = self.rng.random() * sum(w)
        pick = keys[-1]
        for k, wk in zip(keys, w):
            r -= wk
            if r <= 0:
                pick = k
                break
        self._start(pick)

    def _start(self, a: str) -> None:
        rng, n, lo = self.rng, self.needs, self.loco
        mid = (lo.min_x + lo.max_x) / 2
        self.act, self.t, self.phase, self.phase_t = a, 0.0, 0, 0.0
        if a == "rest":
            self.dur = (6 + rng.random() * 22) * (0.6 + 0.8 * (1 - self.traits.activity))
        elif a == "explore":
            self.legs = 1 + rng.randrange(3)
            self.tx = self._random_x()
        elif a == "groom":
            self.dur = 6 + rng.random() * 9
        elif a == "affection":
            self.tx = mid + (rng.random() - 0.5) * (lo.max_x - lo.min_x) * 0.3
            self.dur = 8 + rng.random() * 8
        elif a == "startle":
            self.tx = lo.max_x - 3 if lo.x < mid else lo.min_x + 3
        elif a == "sleep":
            self.tx = lo.min_x + 2 if lo.x < mid else lo.max_x - 2

    def _random_x(self) -> float:
        lo = self.loco
        span = lo.max_x - lo.min_x
        for _ in range(6):
            x = lo.min_x + self.rng.random() * span
            if abs(x - lo.x) > min(12.0, span * 0.3):
                return x
        return (lo.min_x + lo.max_x) / 2

    def _walk_to(self, x: float, speed: float) -> bool:
        self._target, self._speed = x, speed
        return self.loco.arrived(clamp(x, self.loco.min_x, self.loco.max_x))

    # ---------- 各行為 ----------
    def _rest(self, dt: float, s: Stim) -> None:
        if self.t > self.dur:
            self._choose()

    def _sleep(self, dt: float, s: Stim) -> None:
        if self.phase == 0:
            if self._walk_to(self.tx, WALK * 0.6) or self.t > 25:
                self.phase, self.phase_t = 1, 0.0
        elif self.phase == 1:
            if self.needs.fatigue < 0.06:
                self.phase, self.phase_t = 2, 0.0
        elif self.phase == 2:  # 醒來、打哈欠
            if self.phase_t > 1.4:
                self.phase, self.phase_t = 3, 0.0
        elif self.phase_t > 1.8:  # 伸懶腰完
            self._choose()

    def _explore(self, dt: float, s: Stim) -> None:
        self.needs.boredom = max(0.0, self.needs.boredom - dt * 0.004)
        if self.phase == 0:
            if self._walk_to(self.tx, WALK * 0.75) or self.t > 30:
                self.phase, self.phase_t, self.dur = 1, 0.0, 1 + self.rng.random() * 2.5
        elif self.phase_t > self.dur:
            self.legs -= 1
            if self.legs <= 0:
                self._choose()
            else:
                self.tx, self.phase, self.t = self._random_x(), 0, 0.0

    def _groom(self, dt: float, s: Stim) -> None:
        self.needs.fear = max(0.0, self.needs.fear - dt * 0.02)
        if self.t > self.dur:
            self._choose()

    def _watch(self, dt: float, s: Stim) -> None:
        lo = self.loco
        gx = lo.min_x + s.motion_x * (lo.max_x - lo.min_x)
        if s.motion > 0.2 and self.needs.boredom > 0.25:
            self._walk_to(gx, WALK * 0.8)
        self.motion_quiet = self.motion_quiet + dt if s.motion < 0.04 else 0.0
        if self.motion_quiet > 2.5 or self.t > 30:
            self._choose()

    def _startle(self, dt: float, s: Stim) -> None:
        if self.phase == 0:
            if self.phase_t > 0.35:
                self.phase, self.phase_t = (1 if self.needs.fear > 0.45 else 2), 0.0
        elif self.phase == 1:
            if self._walk_to(self.tx, RUN) or self.phase_t > 6:
                self.phase, self.phase_t = 2, 0.0
        elif self.needs.fear < 0.15 or self.phase_t > 20:
            self._choose()

    def _affection(self, dt: float, s: Stim) -> None:
        if self.phase == 0:
            if self._walk_to(self.tx, WALK) or self.t > 15:
                self.phase, self.phase_t = 1, 0.0
            return
        self.needs.loneliness = max(0.0, self.needs.loneliness - dt * 0.004)
        if self.phase_t > self.dur:
            self._choose()

    def _petted(self, dt: float, s: Stim) -> None:
        if self.since_stroke > 1.2:
            return self._choose()
        n, tr = self.needs, self.traits
        region = self.last_region or "back"
        sp = self.last_speed
        speed_ok = 0.6 if sp < 4 else 1.0 if sp < 70 else clamp(1 - (sp - 70) / 80, 0, 1)
        pleasure = CAT_LIKE[region] * (0.5 + tr.sociability) * speed_ok - n.fear * 0.8
        tol = 15 + 50 * tr.sociability
        self.overstim += dt / tol * (3 if region == "belly" else 1)
        if pleasure > 0.35 and self.overstim < 0.75:
            self.pet_branch = "enjoy_pet"
            n.loneliness = max(0.0, n.loneliness - dt * 0.02)
            n.fear = max(0.0, n.fear - dt * 0.03)
        elif self.overstim < 1 and pleasure > 0.08:
            self.pet_branch = "annoyed"
        else:
            self.pet_branch = "refuse"
            if self.phase != 9:
                self.phase, self.phase_t = 9, 0.0
            if self.phase_t > 0.35:
                n.fear = clamp(n.fear + 0.05, 0, 1)
                self._start("explore")


assert set(CAT_LIKE) == set(REGIONS)
