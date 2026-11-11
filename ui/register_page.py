from __future__ import annotations

import threading

import cv2
from PyQt5.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.onscreen_keyboard import OnScreenKeyboard


class RegisterPage(QMainWindow):
    fingerprint_result_signal = pyqtSignal(bool, object)

    def __init__(self, face_service, fingerprint_service) -> None:
        super().__init__()
        self.face_service = face_service
        self.fingerprint_service = fingerprint_service
        self._fingerprint_busy = False

        self.setWindowTitle("住户注册")
        self.resize(1100, 760)

        self.current_frame = None
        self.cap = cv2.VideoCapture(0)

        self._init_ui()
        self.fingerprint_result_signal.connect(self._finish_register_fingerprint)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_frame)
        self.timer.start(30)

    def _init_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(20)

        # 左侧摄像头
        left_layout = QVBoxLayout()
        self.camera_label = QLabel("摄像头画面")
        self.camera_label.setFixedSize(640, 520)
        self.camera_label.setAlignment(Qt.AlignCenter)
        self.camera_label.setStyleSheet("""
            QLabel {
                background-color: #F5F7FA;
                border: 1px solid #D8E1EB;
                border-radius: 14px;
            }
        """)

        self.capture_btn = QPushButton("拍照并注册人脸")
        self.capture_btn.clicked.connect(self.register_face)

        left_layout.addWidget(self.camera_label)
        left_layout.addWidget(self.capture_btn)

        # 右侧表单
        right_layout = QVBoxLayout()
        right_layout.setSpacing(12)

        title = QLabel("用户注册")
        title.setStyleSheet("font-size: 24px; font-weight: 700; color: #2F4F6F;")

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("请输入用户名")
        self.name_edit.installEventFilter(self)
        self.keyboard = None
        self._keyboard_showing = False

        self.role_box = QComboBox()
        self.role_box.addItems(["owner", "visitor"])

        self.face_radio = QRadioButton("仅人脸注册")
        self.finger_radio = QRadioButton("仅指纹注册")
        self.both_radio = QRadioButton("人脸 + 指纹注册")
        self.face_radio.setChecked(True)

        self.finger_btn = QPushButton("注册指纹")
        self.finger_btn.clicked.connect(self.register_fingerprint)

        self.result_box = QTextEdit()
        self.result_box.setReadOnly(True)

        self.finish_btn = QPushButton("完成注册")
        self.finish_btn.clicked.connect(self.finish_register)

        right_layout.addWidget(title)
        right_layout.addWidget(QLabel("用户名"))
        right_layout.addWidget(self.name_edit)
        right_layout.addWidget(QLabel("用户类型"))
        right_layout.addWidget(self.role_box)
        right_layout.addWidget(self.face_radio)
        right_layout.addWidget(self.finger_radio)
        right_layout.addWidget(self.both_radio)
        right_layout.addWidget(self.finger_btn)
        right_layout.addWidget(QLabel("注册结果"))
        right_layout.addWidget(self.result_box, 1)
        right_layout.addWidget(self.finish_btn)

        main_layout.addLayout(left_layout, 3)
        main_layout.addLayout(right_layout, 2)

        self.pending_finger_id = None
        self.pending_face_user_id = None
        self.face_registered = False

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.name_edit and event.type() == QEvent.MouseButtonPress:
            QTimer.singleShot(0, self.show_username_keyboard)
        return super().eventFilter(watched, event)

    def show_username_keyboard(self) -> None:
        if self._keyboard_showing:
            return

        self._keyboard_showing = True
        try:
            if self.keyboard is None:
                self.keyboard = OnScreenKeyboard(self.name_edit, self)

            x = self.x() + max(20, (self.width() - self.keyboard.width()) // 2)
            y = self.y() + max(80, self.height() - self.keyboard.height() - 40)
            self.keyboard.move(x, y)
            self.keyboard.show()
            self.keyboard.raise_()
            self.keyboard.activateWindow()
        finally:
            QTimer.singleShot(300, self._allow_keyboard_show)

    def _allow_keyboard_show(self) -> None:
        self._keyboard_showing = False

    def update_frame(self) -> None:
        ok, frame = self.cap.read()
        if not ok:
            return

        self.current_frame = frame
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(image).scaled(
            self.camera_label.width(),
            self.camera_label.height(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.camera_label.setPixmap(pixmap)

    def register_face(self) -> None:
        if self.current_frame is None:
            QMessageBox.warning(self, "提示", "当前没有摄像头画面")
            return

        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "提示", "请先输入用户名")
            return

        username = self.name_edit.text().strip()
        role = self.role_box.currentText()

        mode = "face"
        if self.both_radio.isChecked():
            mode = "both"

        user_id = self.face_service.register_face_user(
            username=username,
            role=role,
            frame=self.current_frame,
            register_mode=mode,
            finger_id=self.pending_finger_id,
        )

        if user_id:
            self.face_registered = True
            self.pending_face_user_id = user_id
            if self.both_radio.isChecked() and self.pending_finger_id is not None:
                self.face_service.update_user_fingerprint(user_id, self.pending_finger_id)
            self.result_box.append(f"人脸注册成功：{username} / {role}")
        else:
            self.result_box.append("人脸注册失败，请重新拍摄")

    def register_fingerprint(self) -> None:
        if self._fingerprint_busy:
            self.result_box.append("指纹正在录入，请稍等")
            return

        self._fingerprint_busy = True
        self.finger_btn.setEnabled(False)
        self.result_box.append("开始录入指纹，请按提示操作...")
        threading.Thread(target=self._register_fingerprint_worker, daemon=True).start()

    def _register_fingerprint_worker(self) -> None:
        try:
            ok, finger_id = self.fingerprint_service.register_fingerprint()
        except Exception:
            ok, finger_id = False, None
        self.fingerprint_result_signal.emit(ok, finger_id)

    def _finish_register_fingerprint(self, ok: bool, finger_id) -> None:
        self._fingerprint_busy = False
        self.finger_btn.setEnabled(True)
        if ok:
            self.pending_finger_id = finger_id
            self.result_box.append(f"指纹注册成功，模板ID：{finger_id}")
            if self.both_radio.isChecked() and self.pending_face_user_id is not None:
                self.face_service.update_user_fingerprint(self.pending_face_user_id, finger_id)
                self.result_box.append("已绑定到当前人脸用户")
        else:
            self.result_box.append("指纹注册失败")

    def finish_register(self) -> None:
        username = self.name_edit.text().strip()
        role = self.role_box.currentText()

        if not username:
            QMessageBox.warning(self, "提示", "请输入用户名")
            return

        if self.finger_radio.isChecked():
            if self.pending_finger_id is None:
                QMessageBox.warning(self, "提示", "请先注册指纹")
                return

            self.face_service.repository.execute(
                """
                INSERT INTO user (
                    username, utype, role, register_mode, image, features, finger_id, ctime
                ) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
                """,
                (username, role, role, "fingerprint", None, None, self.pending_finger_id),
            )
            QMessageBox.information(self, "成功", "指纹用户注册完成")
            self.close()
            return

        if self.both_radio.isChecked():
            if not self.face_registered or self.pending_finger_id is None:
                QMessageBox.warning(self, "提示", "请先完成人脸与指纹注册")
                return
            if self.pending_face_user_id is not None:
                self.face_service.update_user_fingerprint(self.pending_face_user_id, self.pending_finger_id)
            QMessageBox.information(self, "成功", "多模态用户注册完成")
            self.close()
            return

        if self.face_radio.isChecked():
            if not self.face_registered:
                QMessageBox.warning(self, "提示", "请先拍照注册人脸")
                return
            QMessageBox.information(self, "成功", "人脸用户注册完成")
            self.close()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.timer.stop()
        if self.cap:
            self.cap.release()
        super().closeEvent(event)
