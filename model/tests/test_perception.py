"""感知 v1 的合成資料測試：python -m unittest tests.test_perception（不需要 MediaPipe、Silero、PyTorch）"""
import os
import subprocess
import tempfile
import unittest

import numpy as np

from perception.audio import SR, encode_audio
from perception.encode import encode_file
from perception.evaluate import score
from perception.schema_v1 import DT, IDX, NAMES, PHASE0_SUBSET, RANGES
from perception.touch import TouchSample, encode_touch
from perception.video import FaceObs, VideoEncoder
from petmodel.schema import FEATURES


def tone(sec, db, f=440.0):
    t = np.arange(int(sec * SR)) / SR
    return (10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * f * t)).astype(np.float32)


class SchemaTest(unittest.TestCase):
    def test_phase0_subset_matches_reaction_core(self):
        # 反應核心第 0 階段的 16 個感知欄位要和這裡同名同順序
        self.assertEqual(PHASE0_SUBSET, FEATURES[:16])
        self.assertEqual(len(NAMES), 22)


class AudioTest(unittest.TestCase):
    def test_level_and_loud_onset(self):
        wav = np.concatenate([tone(2.0, -40), tone(0.05, -3), tone(1.0, -40)])
        X = encode_audio(wav, 30)
        self.assertTrue((X[:, 0] == 1).all())
        self.assertAlmostEqual(float(X[5, 1]), 20 / 60, delta=0.02)  # −40 dB → 0.333
        loud = np.flatnonzero(X[:, 2])
        self.assertEqual(loud.tolist(), [20])  # 2.0 秒 = 第 20 步
        self.assertGreater(X[20, 1], 0.9)

    def test_quiet_jump_is_not_loud(self):
        # 高了 20 dB 但音量只到 −40 dB（0.33）：不算突然大聲
        wav = np.concatenate([tone(2.0, -60), tone(0.3, -40)])
        self.assertEqual(encode_audio(wav, 23)[:, 2].sum(), 0)

    def test_mic_off_and_vad(self):
        self.assertFalse(encode_audio(None, 10).any())
        wav = tone(1.0, -30)
        n = len(wav) // 512
        probs = np.zeros(n, np.float32)
        probs[n // 2:] = 0.9  # 後半段是人聲
        X = encode_audio(wav, 10, vad=lambda w: probs)
        self.assertEqual(X[:4, 3].sum(), 0)
        self.assertTrue((X[6:, 3] == 1).all())

    def test_causal(self):
        wav = np.concatenate([tone(2.0, -40), tone(1.0, -40)])
        a = encode_audio(wav, 30)
        wav2 = wav.copy()
        wav2[int(2.5 * SR):] = tone(0.5, -3)  # 改未來
        b = encode_audio(wav2, 30)
        np.testing.assert_array_equal(a[:25], b[:25])


class TouchTest(unittest.TestCase):
    def test_stroke_on_back(self):
        region = lambda x, y, t: "back" if 100 <= x <= 600 else None
        s = [TouchSample(1.0, 150, 300, "down")]
        s += [TouchSample(1.0 + 0.02 * i, 150 + 6 * i, 300, "move") for i in range(1, 51)]  # 300 px/s，1 秒
        s += [TouchSample(2.0, 450, 300, "up")]
        X = encode_touch(s, 30, region, px_per_world=1.5)
        self.assertEqual(X[:10].sum(), 0)
        mid = X[15]
        self.assertEqual(mid[2], 1)  # back
        self.assertEqual(mid[6], 1)  # stroking
        self.assertAlmostEqual(float(mid[7]), 300 / 1.5 / 100, delta=0.05)
        self.assertEqual(X[:, 8].sum(), 0)  # 不是戳

    def test_poke(self):
        region = lambda x, y, t: "head"
        X = encode_touch([TouchSample(0.52, 10, 10, "down"), TouchSample(0.60, 11, 10, "up")], 10, region)
        self.assertEqual(np.flatnonzero(X[:, 8]).tolist(), [6])
        self.assertEqual(X[5, 0], 1)
        self.assertEqual(X[:, 6].sum(), 0)

    def test_longest_region_wins(self):
        region = lambda x, y, t: "head" if x < 50 else "cheek"
        s = [TouchSample(0.0, 40, 0, "down"), TouchSample(0.03, 45, 0, "move"), TouchSample(0.04, 60, 0, "move"),
             TouchSample(0.099, 70, 0, "up")]
        self.assertEqual(encode_touch(s, 1, region)[0, 1], 1)  # 臉頰摸了 0.06 秒，頭 0.04 秒


class FakeFace:
    def __init__(self, cx=0.75, w=0.3, turned=0.0):
        self.calls, self.cx, self.w, self.turned = 0, cx, w, turned

    def __call__(self, frame, t_ms):
        self.calls += 1
        return FaceObs(0.9, self.cx, self.w, (0.65, 0.4), (0.85, 0.4), (0.75 + self.turned, 0.5))


class VideoTest(unittest.TestCase):
    def frames(self, n, move_from=None):
        out = []
        for k in range(n):
            f = np.zeros((120, 160, 3), np.uint8)
            x = 20 if move_from is None or k < move_from else 50 + 30 * ((k - move_from) % 3)
            f[40:80, x:x + 40] = 255
            out.append(f)
        return out

    def test_motion_burst_and_face(self):
        face = FakeFace()
        enc = VideoEncoder(face_fn=face)
        X = np.stack([enc.step(f, k * 100) for k, f in enumerate(self.frames(30, move_from=20))])
        self.assertTrue((X[:, 0] == 1).all())
        self.assertEqual(X[:20, 1].max(), 0)
        self.assertEqual(X[20, 2], 1)  # 開始動的那一步
        self.assertEqual(X[19, 2], 0)
        self.assertTrue((X[:, 3] == 1).all())
        self.assertAlmostEqual(float(X[0, 4]), 0.5, places=5)
        self.assertAlmostEqual(float(X[0, 5]), 0.3, places=5)
        self.assertAlmostEqual(float(X[0, 6]), 1.0, places=5)
        # 畫面不動時每 0.5 秒才跑一次模型；開始動之後每步都跑
        self.assertLess(face.calls, 20)
        for k in range(len(X)):
            for name in NAMES[-9:]:
                lo, hi = RANGES[name]
                self.assertTrue(lo <= X[k, IDX[name] - 13] <= hi, (k, name))

    def test_turned_face_and_camera_off(self):
        enc = VideoEncoder(face_fn=FakeFace(turned=0.1))
        x = enc.step(self.frames(1)[0], 0)
        self.assertAlmostEqual(float(x[6]), 0.5, places=5)  # 鼻尖偏了半個眼距
        self.assertFalse(enc.step(None, 100).any())

    def test_wave(self):
        xs = [0.3, 0.45, 0.3, 0.45, 0.3, 0.45, 0.3, 0.45, 0.3, 0.45]
        enc = VideoEncoder(hand_fn=lambda f, t: [xs[t // 100]], gate=0.0)
        X = np.stack([enc.step(f, k * 100) for k, f in enumerate(self.frames(10, move_from=0))])
        self.assertTrue((X[:, 7] == 1).all())
        self.assertEqual(X[:2, 8].sum(), 0)
        self.assertEqual(X[-1, 8], 1)
        still = VideoEncoder(hand_fn=lambda f, t: [0.4], gate=0.0)
        Y = np.stack([still.step(f, k * 100) for k, f in enumerate(self.frames(10, move_from=0))])
        self.assertEqual(Y[:, 8].sum(), 0)


class EncodeFileTest(unittest.TestCase):
    def test_video_with_clap(self):
        # 用 ffmpeg 做 3 秒影片：前 2 秒不動、之後方塊左右跳；聲音在 1.5 秒有一聲很大的聲音
        with tempfile.TemporaryDirectory() as d:
            wav = np.concatenate([tone(1.5, -40), tone(0.05, -2, 1000), tone(1.45, -40)])
            wpath, vpath = os.path.join(d, "a.f32"), os.path.join(d, "v.mp4")
            wav.tofile(wpath)
            fc = "[0][1]overlay=x='if(gte(t,2),40+60*mod(floor(t*10),2),40)':y=40[v]"
            subprocess.run(["ffmpeg", "-v", "error", "-y",
                            "-f", "lavfi", "-i", "color=c=black:s=160x120:r=30:d=3",
                            "-f", "lavfi", "-i", "color=c=white:s=40x40:r=30:d=3",
                            "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", wpath,
                            "-filter_complex", fc, "-map", "[v]", "-map", "2:a",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", vpath], check=True)
            X, enc = encode_file(vpath, vad=False)
        self.assertGreaterEqual(len(X), 29)
        loud = np.flatnonzero(X[:, IDX["sound_loud_onset"]])
        self.assertTrue(len(loud) >= 1 and abs(loud[0] - 15) <= 1, loud)
        self.assertEqual(X[:19, IDX["cam_motion"]].max(), 0)
        self.assertGreater(X[21:, IDX["cam_motion"]].max(), 0.05)
        rows = score(X, [(1.5, 1.6, "sound_loud_onset")])
        self.assertEqual(rows[0]["events_found"], 1)


if __name__ == "__main__":
    unittest.main()
