"""感知 v1 的介面：每 0.1 秒一個 22 維的事件向量 x_t。

規格在 Claude Doc「Pet Overlay｜需求、技術與架構總整理」→「模型設計」→「感知層」。
規則：順序與範圍寫死；要加欄位只能加在最後；感測器關掉時，「開著」那欄和底下的欄位都是 0。
第 t 步代表 [0.1t, 0.1t + 0.1) 秒，只用到這一步結束以前的資料（不偷看未來）。
"""
from __future__ import annotations

DT = 0.1
REGIONS = ["head", "cheek", "back", "belly", "tail", "legs"]

TOUCH = [f"touch_{r}" for r in REGIONS] + ["touch_stroking", "touch_speed", "touch_poke"]
AUDIO = ["mic_on", "sound_level", "sound_loud_onset", "voice_now"]
VIDEO = ["cam_on", "cam_motion", "cam_motion_burst",
         "face_present", "face_x", "face_size", "face_frontal",
         "hand_present", "hand_wave"]
NAMES = TOUCH + AUDIO + VIDEO
assert len(NAMES) == 22

# (最小, 最大)；測試會檢查輸出都落在這裡
RANGES = {n: (0.0, 1.0) for n in NAMES}
RANGES["touch_speed"] = (0.0, 2.5)
RANGES["face_x"] = (-1.0, 1.0)

IDX = {n: i for i, n in enumerate(NAMES)}
SL_TOUCH = slice(0, len(TOUCH))
SL_AUDIO = slice(len(TOUCH), len(TOUCH) + len(AUDIO))
SL_VIDEO = slice(len(TOUCH) + len(AUDIO), len(NAMES))

# 反應核心第 0 階段（33 維）用到的是其中 16 維：觸控 9 + 聽覺 4 + 視覺前 3。
# 臉、手（7 維）要到感知 v1 接上反應核心時，加在 33 維的最後面、新權重從 0 開始微調。
PHASE0_SUBSET = TOUCH + AUDIO + VIDEO[:3]
