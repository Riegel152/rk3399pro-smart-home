from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np

from common.logger import get_logger

logger = get_logger("ai_sdk_wrapper")


class AISDKWrapper:
    def __init__(self, sdk_enabled: bool = False, sdk_library_path: str = "") -> None:
        self.sdk_enabled = sdk_enabled
        self.sdk_library_path = sdk_library_path

        cascade_path = self._find_haar_cascade()
        if cascade_path is None:
            logger.warning("未找到 haarcascade_frontalface_default.xml，人脸检测将不可用")
            self.face_detector = None
        else:
            logger.info(f"使用级联文件: {cascade_path}")
            self.face_detector = cv2.CascadeClassifier(cascade_path)

    def _find_haar_cascade(self) -> Optional[str]:
        candidates = []

        # 新版 opencv-python 常见写法
        if hasattr(cv2, "data") and hasattr(cv2.data, "haarcascades"):
            candidates.append(
                str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
            )

        # Debian / Ubuntu 常见路径
        candidates.extend([
            "/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml",
            "/usr/share/opencv/haarcascades/haarcascade_frontalface_default.xml",
            "/usr/local/share/opencv4/haarcascades/haarcascade_frontalface_default.xml",
            "/usr/local/00_demo/01_opencv/share/OpenCV/haarcascades/haarcascade_frontalface_default.xml",
            "/usr/local/00_demo/01_opencv/share/OpenCV/haarcascades/haarcascade_frontalface_default.xml"
        ])

        for path in candidates:
            if Path(path).exists():
                return path
        return None

    def detect_face(self, frame: np.ndarray) -> Optional[Dict[str, Any]]:
        if self.face_detector is None:
            return None

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.face_detector.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5)
        if len(faces) == 0:
            return None

        x, y, w, h = max(faces, key=lambda item: item[2] * item[3])
        return {"bbox": (int(x), int(y), int(w), int(h))}

    def extract_feature(self, frame: np.ndarray, bbox: tuple[int, int, int, int]) -> list[float]:
        x, y, w, h = bbox
        roi = frame[y:y + h, x:x + w]
        if roi.size == 0:
            return []

        resized = cv2.resize(roi, (64, 64))
        avg_color = (resized.mean(axis=(0, 1)) / 255.0).astype(float).tolist()

        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        gray_float = gray.astype(np.float32) / 255.0

        block_features = []
        for row in range(0, 64, 16):
            for col in range(0, 64, 16):
                block = gray_float[row:row + 16, col:col + 16]
                block_features.append(float(block.mean()))
                block_features.append(float(block.std()))

        hist = cv2.calcHist([gray], [0], None, [16], [0, 256]).flatten()
        hist_sum = float(hist.sum())
        if hist_sum > 0:
            hist = hist / hist_sum

        return avg_color + block_features + hist.astype(float).tolist()

    def compare_feature(self, feature1: list[float], feature2: list[float]) -> float:
        if not feature1 or not feature2:
            return 0.0
        if len(feature1) != len(feature2):
            if len(feature1) >= 3 and len(feature2) == 3:
                feature1 = feature1[:3]
            elif len(feature2) >= 3 and len(feature1) == 3:
                feature2 = feature2[:3]
            else:
                return 0.0

        a = np.array(feature1, dtype=float)
        b = np.array(feature2, dtype=float)
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        if denom == 0:
            return 0.0

        score = float(np.dot(a, b) / denom)
        return max(0.0, min(1.0, score))
