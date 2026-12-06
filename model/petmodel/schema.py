"""模組之間的介面（資料格式）。

感知（或紀錄 App）→ 事件特徵 → 反應核心 → 意圖 + 害怕程度 → 物種包（動作）。
每一塊各自訓練，靠這裡定義的格式接起來。改格式時，所有模組和資料都要一起改。
"""
from __future__ import annotations

DT = 0.1  # 一步 = 0.1 秒（10 Hz）。反應核心只決定「想做什麼」，不用跟畫面一樣 60 Hz。

# 觸控部位：通用格式「部位、時長、速度」裡的「部位」。換物種時，物種包要提供同一組部位。
REGIONS = ["head", "cheek", "back", "belly", "tail", "legs"]

# 意圖：反應核心的輸出。名稱刻意寫成跨物種通用的，貓要怎麼演由物種包決定。
INTENTS = [
    ("rest", "休息"),
    ("sleep", "睡覺"),
    ("explore", "探索"),
    ("groom", "理毛"),  # 通用意思：整理自己
    ("watch", "注視"),
    ("avoid", "躲開"),
    ("approach", "靠近"),
    ("enjoy_pet", "享受撫摸"),
    ("annoyed", "不耐煩"),
    ("refuse", "拒絕"),
]
INTENT_IDS = [k for k, _ in INTENTS]
INTENT_ZH = [z for _, z in INTENTS]
N_INTENTS = len(INTENTS)
I = {k: i for i, k in enumerate(INTENT_IDS)}

# 每一步的輸入特徵（順序固定）
FEATURES = (
    [f"touch_{r}" for r in REGIONS]  # 摸到的部位（one-hot；沒摸 = 全 0）
    + ["touch_stroking", "touch_speed", "touch_poke"]  # 正在摸、速度（/100）、這一步戳了一下
    + ["mic_on", "sound_level", "sound_loud_onset", "voice_now"]  # 聽覺
    + ["cam_on", "cam_motion", "cam_motion_burst"]  # 視覺
    + ["need_fatigue", "need_boredom", "need_loneliness"]  # 身體狀態（慢，由規則模組算）
    + ["trait_activity", "trait_sociability", "trait_fearfulness", "trait_impulsiveness"]  # 個性
    + [f"prev_{k}" for k in INTENT_IDS]  # 上一步的意圖（自己的輸出接回來）
)
N_FEATURES = len(FEATURES)
F = {k: i for i, k in enumerate(FEATURES)}
