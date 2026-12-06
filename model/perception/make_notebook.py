"""產生 Kaggle 用的 notebooks/perception_v1.ipynb：把 perception/*.py 原樣寫進 %%writefile 儲存格，
所以 notebook 不用 clone repo，和這裡的程式碼永遠一致。改了程式碼就重跑：

    cd model && python -m perception.make_notebook
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["__init__.py", "schema_v1.py", "touch.py", "audio.py", "video.py", "mp_models.py", "encode.py", "evaluate.py"]


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


INTRO = """
# 感知層 v1：用你的影片測一次

把一段影片（前鏡頭自拍、有聲音）變成每 0.1 秒 22 維的事件向量 x_t，畫出來，看偵測得準不準、要花多少時間。

**要準備**
1. Kaggle 右邊 Settings → **Internet 打開**（要先通過手機驗證），才能裝套件、下載模型。
2. 用手機前鏡頭錄 30–60 秒，手機放桌上、人在鏡頭前。照順序做：
   不動 5 秒 → 說話 5 秒 → 拍一下手 → 揮手 3 秒 → 頭轉向旁邊 3 秒 → 離開畫面 5 秒 → 回來。
3. 右邊 **Add Input → Upload** 上傳影片（mp4／mov 都可以）。
4. （可以不做）照下面「標記」那格的格式寫一個 labels.csv 一起上傳，就能算準確率。

**看完把這些貼回來**：「摘要」那格的輸出、圖、「花多少時間」那行、你覺得哪裡偵測錯了。
"""

INSTALL = """
# 1. 安裝（Kaggle 已經有 numpy、opencv、torch、matplotlib）
!pip install -q mediapipe "silero-vad>=6"
"""

DOWNLOAD = """
# 3. 下載臉部、手部模型（Google MediaPipe，Apache-2.0）
import os, urllib.request
from perception.mp_models import MODEL_URLS
os.makedirs("models", exist_ok=True)
paths = {}
for k, url in MODEL_URLS.items():
    p = os.path.join("models", url.rsplit("/", 1)[1])
    if not os.path.exists(p):
        try:
            urllib.request.urlretrieve(url, p)
        except Exception as e:
            print(f"{k} 模型下載失敗：{e}\\n→ 到 MediaPipe 官方頁面（Face Detector / Hand Landmarker 的 Models 段落）手動下載，上傳後把路徑填到 paths['{k}']")
            continue
    paths[k] = p
    print(k, p, os.path.getsize(p) // 1024, "KB")
"""

PICK = """
# 4. 找影片（上傳到 /kaggle/input 的第一個影片；也可以直接改 VIDEO）
import glob
vids = sorted(f for ext in ("mp4", "mov", "MP4", "MOV", "mkv", "webm") for f in glob.glob(f"/kaggle/input/**/*.{ext}", recursive=True))
print("\\n".join(vids) or "沒找到影片：先 Add Input 上傳")
VIDEO = vids[0] if vids else None
"""

RUN = """
# 5. 跑感知層
import time, numpy as np
from perception.encode import encode_file
from perception.schema_v1 import NAMES, DT
t0 = time.time()
X, enc = encode_file(VIDEO, face=paths.get("face"), hand=paths.get("hand"), vad=True)
np.savez_compressed("x.npz", X=X, names=np.array(NAMES), dt=DT)
print(f"{len(X)} 步（{len(X) * DT:.1f} 秒），整段花了 {time.time() - t0:.1f} 秒")
print("花多少時間（視覺）：" + enc.stats.summary())
print("\\n摘要")
for i, n in enumerate(NAMES):
    c = X[:, i]
    print(f"  {n:18s} 平均 {c.mean():.3f}  最大 {c.max():.3f}  非零 {np.mean(c != 0):.0%}")
"""

PLOT = """
# 6. 畫出來：上面是全部 22 維（橫軸秒），下面是幾個重點
import matplotlib.pyplot as plt
t = np.arange(len(X)) * DT
fig, ax = plt.subplots(2, 1, figsize=(14, 9), gridspec_kw={"height_ratios": [3, 2]})
ax[0].imshow(X.T, aspect="auto", interpolation="nearest", cmap="viridis", vmin=-1, vmax=1,
             extent=[0, len(X) * DT, len(NAMES) - 0.5, -0.5])
ax[0].set_yticks(range(len(NAMES)), NAMES, fontsize=8)
for n in ["sound_level", "sound_loud_onset", "voice_now", "cam_motion", "cam_motion_burst",
          "face_present", "face_frontal", "hand_present", "hand_wave"]:
    ax[1].plot(t, X[:, NAMES.index(n)], label=n)
ax[1].legend(ncol=3, fontsize=8); ax[1].set_xlabel("秒 (s)")
plt.tight_layout(); plt.savefig("perception_v1.png", dpi=110); plt.show()
"""

LABELS = """
# 7.（可以不做）跟你的標記比：labels.csv 每行一段「start,end,name」（秒），name 用上面的欄名
# 例如：
#   start,end,name
#   5,10,voice_now
#   10.2,10.4,sound_loud_onset
#   11,14,hand_wave
#   0,25,face_present
import csv
from perception.evaluate import score
labs = sorted(glob.glob("/kaggle/input/**/labels*.csv", recursive=True))
if labs:
    with open(labs[0], encoding="utf-8") as f:
        L = [(float(r["start"]), float(r["end"]), r["name"].strip()) for r in csv.DictReader(f)]
    print("| 欄位 | 逐步準確率 | 精確率 | 召回率 | 標記事件抓到 | 輸出段落對到 |\\n|---|---|---|---|---|---|")
    for r in score(X, L):
        print(f"| {r['name']} | {r['acc']:.0%} | {r['precision']:.0%} | {r['recall']:.0%} | {r['events_found']}/{r['events']} | {r['pred_runs_ok']}/{r['pred_runs']} |")
else:
    print("沒有 labels.csv：跳過")
"""

TUNE = """
# 8.（可以不做）調門檻再跑一次：動作量太容易滿就把 motion_gain 調小；突然大動作太多就把 burst_thr 調大
# X, enc = encode_file(VIDEO, face=paths.get("face"), hand=paths.get("hand"), vad=True, motion_gain=5.0, burst_thr=0.2)
"""


def build() -> dict:
    cells = [md(INTRO), code(INSTALL), md("## 2. 感知層程式碼（從 repo 的 `model/perception/` 自動產生，不用改）")]
    for name in FILES:
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            cells.append(code(f"%%writefile perception/{name}\n" + f.read()))
    cells.insert(3, code("import os\nos.makedirs('perception', exist_ok=True)"))
    cells += [code(DOWNLOAD), code(PICK), code(RUN), code(PLOT), code(LABELS), code(TUNE)]
    for i, c in enumerate(cells):
        c["id"] = f"c{i:02d}"
    return {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                         "language_info": {"name": "python"}},
            "nbformat": 4, "nbformat_minor": 5}


def main() -> None:
    out = os.path.join(HERE, "..", "notebooks", "perception_v1.ipynb")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(build(), f, ensure_ascii=False, indent=1)
    print("wrote", os.path.normpath(out))


if __name__ == "__main__":
    main()
