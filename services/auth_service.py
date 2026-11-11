from __future__ import annotations

from typing import Optional

import numpy as np

from common.logger import get_logger
from data.repository import Repository
from services.device_service import DeviceService
from services.face_service import FaceService
from services.voice_service import VoiceService


logger = get_logger("auth_service")


class AuthService:
    def __init__(
        self,
        repository: Repository,
        face_service: FaceService,
        device_service: DeviceService,
        voice_service: VoiceService,
    ) -> None:
        self.repository = repository
        self.face_service = face_service
        self.device_service = device_service
        self.voice_service = voice_service

    def login_by_face(self, frame: np.ndarray) -> Optional[dict]:
        user = self.face_service.recognize(frame)
        if user:
            logger.info("人脸识别成功: %s", user.get("username"))
            self.device_service.open_door()
            self._welcome_user(user)
            return user
        return None

    def login_by_fingerprint(self, finger_id: int) -> Optional[dict]:
        row = self.repository.fetch_one(
            "SELECT * FROM user WHERE finger_id = ?",
            (finger_id,),
        )
        if row:
            user = dict(row)
            logger.info("指纹识别成功: %s", user.get("username"))
            self.device_service.open_door()
            self._welcome_user(user)
            return user
        return None

    def _welcome_user(self, user: dict) -> None:
        text = "%s，欢迎回家" % user.get("username")
        speak_async = getattr(self.voice_service, "speak_async", None)
        if callable(speak_async):
            speak_async(text)
        else:
            self.voice_service.speak(text)
