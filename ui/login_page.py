from __future__ import annotations

import cv2
from PyQt5.QtCore import QTimer
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from services.auth_service import AuthService


class LoginPage(QMainWindow):
    def __init__(self, auth_service: AuthService, camera_index: int = 0) -> None:
        super().__init__()
        self.auth_service = auth_service
        self.setWindowTitle("人脸登录")
        self.resize(900, 700)

        self.camera_label = QLabel("摄像头未启动")
        self.info_label = QLabel("点击按钮进行人脸登录")
        self.login_btn = QPushButton("人脸登录")
        self.login_btn.clicked.connect(self.login)

        layout = QVBoxLayout()
        layout.addWidget(self.camera_label)
        layout.addWidget(self.info_label)
        layout.addWidget(self.login_btn)

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

        self.cap = cv2.VideoCapture(camera_index)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_frame)
        self.timer.start(30)
        self.current_frame = None

    def update_frame(self) -> None:
        ok, frame = self.cap.read()
        if not ok:
            return
        self.current_frame = frame
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        self.camera_label.setPixmap(QPixmap.fromImage(image))

    def login(self) -> None:
        if self.current_frame is None:
            self.info_label.setText("当前没有摄像头画面")
            return
        user = self.auth_service.login_by_face(self.current_frame)
        if user:
            self.info_label.setText(f"登录成功，用户类型: {user.get('utype')}，分数: {user.get('score'):.3f}")
        else:
            self.info_label.setText("登录失败，未识别到已注册用户")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.timer.stop()
        if self.cap:
            self.cap.release()
        super().closeEvent(event)