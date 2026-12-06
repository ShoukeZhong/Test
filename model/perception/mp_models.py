"""MediaPipe 的轉接：把 Face Detector、Hand Landmarker 包成 video.py 要的 face_fn / hand_fn。

需要：pip install mediapipe；模型檔（Apache-2.0）：
- 臉：blaze_face_short_range.tflite（BlazeFace 短距離，給自拍距離用）
- 手：hand_landmarker.task
API 名稱與結果欄位（FaceDetectorOptions、detect_for_video、bounding_box.origin_x、keypoints、hand_landmarks）
已對過 mediapipe 0.10.32 的原始碼〔本次對話中查證〕。
下載網址見 MODEL_URLS〔訓練記憶：官方範例 notebook 用的網址，這次沒能直接打開確認；下載失敗就到官方頁面
「Face Detector」「Hand Landmarker」的 Models 段落手動下載〕。
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from .video import FaceObs

MODEL_URLS = {
    "face": "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite",
    "hand": "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task",
}


def _image(frame: np.ndarray):
    import mediapipe as mp
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame[..., :3]))


def mediapipe_face(model_path: str, min_conf: float = 0.5):
    import mediapipe as mp
    from mediapipe.tasks.python import vision
    det = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.VIDEO,
        min_detection_confidence=min_conf,
    ))

    def run(frame: np.ndarray, t_ms: int) -> Optional[FaceObs]:
        r = det.detect_for_video(_image(frame), int(t_ms))
        if not r.detections:
            return None
        d = max(r.detections, key=lambda d: d.bounding_box.width * d.bounding_box.height)
        h, w = frame.shape[:2]
        bb, kp = d.bounding_box, d.keypoints  # 框是像素；關鍵點是 0..1：兩眼、鼻尖、嘴、兩耳
        return FaceObs(score=float(d.categories[0].score), cx=(bb.origin_x + bb.width / 2) / w, w=bb.width / w,
                       eye_a=(kp[0].x, kp[0].y), eye_b=(kp[1].x, kp[1].y), nose=(kp[2].x, kp[2].y))

    return run


def mediapipe_hand(model_path: str, num_hands: int = 2):
    import mediapipe as mp
    from mediapipe.tasks.python import vision
    det = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=num_hands,
    ))

    def run(frame: np.ndarray, t_ms: int) -> list:
        r = det.detect_for_video(_image(frame), int(t_ms))
        return [float(h[0].x) for h in r.hand_landmarks]  # 第 0 個關鍵點是手腕

    return run
