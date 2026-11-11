from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from common.logger import get_logger
from data.repository import Repository
from drivers.ai_sdk_wrapper import AISDKWrapper

logger = get_logger("face_service")


class FaceService:
    def __init__(self, repository: Repository, sdk: AISDKWrapper, threshold: float = 0.70) -> None:
        self.repository = repository
        self.sdk = sdk
        self.threshold = threshold

    def detect_face(self, frame: np.ndarray) -> Optional[dict]:
        return self.sdk.detect_face(frame)

    def extract_face_feature(self, frame: np.ndarray) -> list[float]:
        face_info = self.detect_face(frame)
        if not face_info:
            return []
        return self.sdk.extract_feature(frame, face_info["bbox"])

    def save_face_image(self, frame: np.ndarray, username: str) -> str:
        save_dir = Path("assets/faces")
        save_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{username}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
        path = save_dir / filename
        cv2.imwrite(str(path), frame)
        return str(path)

    def register_face_user(
        self,
        username: str,
        role: str,
        frame: np.ndarray,
        register_mode: str = "face",
        finger_id: int | None = None,
    ) -> int | None:
        feature = self.extract_face_feature(frame)
        if not feature:
            logger.warning("注册失败：未检测到人脸")
            return None

        image_path = self.save_face_image(frame, username)
        feature_text = json.dumps(feature, ensure_ascii=False)
        ctime = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        user_id = self.repository.execute_insert(
            """
            INSERT INTO user (
                username, utype, role, register_mode, image, features, finger_id, ctime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                username,
                role,
                role,
                register_mode,
                image_path,
                feature_text,
                finger_id,
                ctime,
            ),
        )
        logger.info("人脸注册成功: id=%s, username=%s, role=%s", user_id, username, role)
        return user_id

    def update_user_fingerprint(
        self,
        user_id: int,
        finger_id: int,
        register_mode: str = "both",
    ) -> None:
        self.repository.execute(
            """
            UPDATE user
            SET finger_id = ?, register_mode = ?
            WHERE id = ?
            """,
            (finger_id, register_mode, user_id),
        )

    def update_user_face(self, user_id: int, frame: np.ndarray, register_mode: str = "both") -> bool:
        feature = self.extract_face_feature(frame)
        if not feature:
            return False

        image_path = self.save_face_image(frame, f"user_{user_id}")
        feature_text = json.dumps(feature, ensure_ascii=False)
        sql = """
        UPDATE user
        SET image = ?, features = ?, register_mode = ?
        WHERE id = ?
        """

        self.repository.execute(sql, (
            image_path,
            feature_text,
            register_mode,
            user_id,
        ))
        return True

    def recognize(self, frame: np.ndarray) -> Optional[dict]:
        face_info = self.detect_face(frame)
        if not face_info:
            return None

        current_feature = self.sdk.extract_feature(frame, face_info["bbox"])
        users = self.repository.fetch_all(
        sql = "SELECT * FROM user WHERE features IS NOT NULL ORDER BY id DESC"
        )

        best_user = None
        best_score = 0.0

        for user in users:
            try:
                stored_feature = json.loads(user["features"])
                score = self.sdk.compare_feature(current_feature, stored_feature)
                if score > best_score:
                    best_score = score
                    best_user = dict(user)
            except Exception as exc:
                logger.exception("用户特征解析失败: %s", exc)

        if best_user and best_score >= self.threshold:
            best_user["score"] = best_score
            return best_user
        return None
