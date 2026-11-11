from __future__ import annotations

import threading
import time
from pathlib import Path

from PyQt5.QtCore import QDateTime, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.version import APP_VERSION
from ui.login_page import LoginPage
from ui.register_page import RegisterPage


BASE_DIR = Path(__file__).resolve().parent.parent
IMAGE_DIR = BASE_DIR / "assets" / "images"


class SettingsDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.home_page = parent
        self.setWindowTitle("系统设置")
        self.resize(460, 280)
        self.setModal(True)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #F5F8FC;
                color: #203040;
                font-family: "Microsoft YaHei";
            }

            QLabel#settingsTitle {
                color: #193B5A;
                font-size: 24px;
                font-weight: 900;
            }

            QLabel#settingsLabel {
                color: #5F7288;
                font-size: 15px;
                font-weight: 700;
            }

            QLabel#settingsValue {
                color: #1F2D3D;
                font-size: 18px;
                font-weight: 800;
            }

            QSlider::groove:horizontal {
                height: 10px;
                border-radius: 5px;
                background-color: #D8E6F5;
            }

            QSlider::sub-page:horizontal {
                border-radius: 5px;
                background-color: #2D8CFF;
            }

            QSlider::handle:horizontal {
                width: 30px;
                height: 30px;
                margin: -10px 0;
                border-radius: 15px;
                background-color: #FFFFFF;
                border: 2px solid #2D8CFF;
            }

            QPushButton#settingsCloseBtn {
                min-height: 42px;
                border-radius: 8px;
                border: 1px solid #BDD9F3;
                background-color: #EEF7FF;
                color: #193B5A;
                font-size: 15px;
                font-weight: 800;
            }

            QPushButton#settingsCloseBtn:pressed {
                background-color: #DDEFFF;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(18)

        title = QLabel("系统设置")
        title.setObjectName("settingsTitle")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        version_row = QHBoxLayout()
        version_label = QLabel("当前版本")
        version_label.setObjectName("settingsLabel")
        version_value = QLabel(APP_VERSION)
        version_value.setObjectName("settingsValue")
        version_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        version_row.addWidget(version_label)
        version_row.addStretch()
        version_row.addWidget(version_value)
        layout.addLayout(version_row)

        volume_row = QHBoxLayout()
        volume_label = QLabel("播报音量")
        volume_label.setObjectName("settingsLabel")
        self.volume_value_label = QLabel("")
        self.volume_value_label.setObjectName("settingsValue")
        self.volume_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        volume_row.addWidget(volume_label)
        volume_row.addStretch()
        volume_row.addWidget(self.volume_value_label)
        layout.addLayout(volume_row)

        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setSingleStep(5)
        self.volume_slider.setPageStep(10)
        self.volume_slider.setValue(self.home_page.get_output_volume())
        self.volume_slider.valueChanged.connect(self._on_volume_value_changed)
        self.volume_slider.sliderReleased.connect(self._apply_volume)
        layout.addWidget(self.volume_slider)

        layout.addStretch()

        close_btn = QPushButton("关闭")
        close_btn.setObjectName("settingsCloseBtn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)

        self.volume_value_label.setText("%d%%" % self.volume_slider.value())

    def _on_volume_value_changed(self, value: int) -> None:
        self.volume_value_label.setText("%d%%" % value)
        if not self.volume_slider.isSliderDown():
            self._apply_volume()

    def _apply_volume(self) -> None:
        self.home_page.set_output_volume(self.volume_slider.value(), preview=True)


class HomePage(QMainWindow):
    ui_task_signal = pyqtSignal(object)
    voice_status_signal = pyqtSignal(str)
    voice_log_signal = pyqtSignal(str)

    def __init__(
        self,
        device_service,
        sensor_service,
        auth_service,
        fingerprint_service,
        face_service,
        voice_service,
        hotspot_service=None,
    ):
        super().__init__()
        self.device_service = device_service
        self.sensor_service = sensor_service
        self.auth_service = auth_service
        self.fingerprint_service = fingerprint_service
        self.face_service = face_service
        self.voice_service = voice_service
        self.hotspot_service = hotspot_service
        self.register_page = None
        self.login_page = None
        self._llm_starting = False
        self._output_volume_percent = 100
        self._fingerprint_busy = False
        self._security_mode_enabled = False
        self._security_alarm_last_ts = 0.0
        self._security_alarm_cooldown_seconds = 8.0
        self._sensor_refresh_busy = False
        self._hotspot_refresh_busy = False

        self.setWindowTitle("智能家居首页")
        self.resize(1200, 780)

        self._init_ui()
        self._refresh_security_button()

        self.ui_task_signal.connect(self._execute_ui_task)
        self.voice_status_signal.connect(self._set_voice_status_text)
        self.voice_log_signal.connect(self.append_log)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_sensor_info)
        self.timer.start(2000)

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._update_clock_text)
        self.clock_timer.start(1000)

        self._update_clock_text()
        self.refresh_state()
        self.update_sensor_info()

    def _img(self, name: str) -> str:
        return str((IMAGE_DIR / name).resolve()).replace("\\", "/")

    def _init_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(14)

        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #F5F8FC;
                color: #203040;
                font-family: "Microsoft YaHei";
            }

            QFrame#topBar {
                border: 1px solid #D8E6F5;
                border-radius: 8px;
                background-image: url(%s);
                background-repeat: no-repeat;
                background-position: center;
                background-color: #EDF6FF;
            }

            QFrame#controlPanel, QFrame#infoPanel, QFrame#logFrame {
                background-color: #FFFFFF;
                border: 1px solid #D8E6F5;
                border-radius: 8px;
            }

            QLabel#pageTitle {
                color: #193B5A;
                font-size: 28px;
                font-weight: 800;
                background: transparent;
            }

            QLabel#pageSubtitle, QLabel#sectionHint {
                color: #5F7288;
                font-size: 13px;
                font-weight: 500;
                background: transparent;
            }

            QLabel#sectionTitle {
                color: #25384C;
                font-size: 17px;
                font-weight: 800;
                background: transparent;
            }

            QLabel#voiceStatus {
                color: #25435F;
                font-size: 14px;
                font-weight: 700;
                background-color: rgba(255, 255, 255, 190);
                border: 1px solid rgba(207, 224, 241, 210);
                border-radius: 8px;
                padding: 8px 12px;
            }

            QFrame#clockPanel {
                background-color: rgba(255, 255, 255, 210);
                border: 1px solid rgba(207, 224, 241, 230);
                border-radius: 8px;
            }

            QLabel#dateLabel {
                color: #193B5A;
                font-size: 22px;
                font-weight: 800;
                background: transparent;
            }

            QLabel#clockTimeLabel {
                color: #0F3154;
                font-size: 36px;
                font-weight: 900;
                background: transparent;
            }

            QFrame#statusCard, QFrame#sensorCard, QFrame#hotspotCard {
                background-color: #F8FBFE;
                border: 1px solid #E0EAF5;
                border-radius: 8px;
            }

            QLabel#cardTitle {
                color: #617386;
                font-size: 13px;
                font-weight: 700;
                background: transparent;
            }

            QLabel#cardValue {
                color: #1F2D3D;
                font-size: 15px;
                font-weight: 600;
                background: transparent;
            }

            QPushButton#tileBtn, QPushButton#primaryTile, QPushButton#dangerTile {
                min-height: 88px;
                text-align: left;
                border-radius: 8px;
                border: 1px solid #D6E4F2;
                background-color: #F7FBFF;
                color: #213A52;
                font-size: 15px;
                font-weight: 700;
                padding: 12px 14px;
            }

            QPushButton#tileBtn:hover, QPushButton#primaryTile:hover {
                background-color: #ECF6FF;
                border-color: #AFCBE8;
            }

            QPushButton#tileBtn:pressed, QPushButton#primaryTile:pressed {
                background-color: #DDEFFF;
            }

            QPushButton#tileBtn[feedback="active"], QPushButton#primaryTile[feedback="active"] {
                background-color: #DFF6EA;
                border-color: #35B879;
                color: #0B5A35;
            }

            QPushButton#primaryTile {
                border-color: #BDD9F3;
                background-color: #EEF7FF;
            }

            QPushButton#dangerTile {
                border-color: #F4C7C7;
                background-color: #FFF7F7;
            }

            QPushButton#dangerTile:hover {
                background-color: #FFF0F0;
                border-color: #E99C9C;
            }

            QPushButton#dangerTile[feedback="active"] {
                background-color: #FFE6E6;
                border-color: #E86464;
                color: #8B1E1E;
            }

            QPushButton#dangerTile[armed="true"] {
                background-color: #FFE6E6;
                border-color: #E86464;
                color: #8B1E1E;
            }

            QPushButton#smartBtn {
                min-height: 44px;
                border-radius: 8px;
                border: 1px solid #F2C385;
                background-color: #FFF7EA;
                color: #8A520F;
                font-size: 14px;
                font-weight: 800;
                padding: 8px 16px;
            }

            QPushButton#smartBtn:hover {
                background-color: #FFEFD4;
            }

            QPushButton#smartBtn[feedback="active"] {
                background-color: #FFE0A8;
                border-color: #D99128;
            }

            QPushButton#settingsBtn {
                min-height: 44px;
                border-radius: 8px;
                border: 1px solid #BDD9F3;
                background-color: #EEF7FF;
                color: #193B5A;
                font-size: 14px;
                font-weight: 800;
                padding: 8px 16px;
            }

            QPushButton#settingsBtn:hover {
                background-color: #E2F1FF;
            }

            QPushButton#settingsBtn[feedback="active"] {
                background-color: #DFF6EA;
                border-color: #35B879;
                color: #0B5A35;
            }

            QTextEdit {
                background-color: #FBFCFE;
                border: none;
                font-size: 13px;
                color: #333333;
                padding: 6px;
            }
            """
            % self._img("ui_v2/home_control_bg.png")
        )

        main_layout.addWidget(self._build_top_bar())

        body_row = QHBoxLayout()
        body_row.setSpacing(14)
        body_row.addWidget(self._build_control_panel(), 3)
        body_row.addWidget(self._build_info_panel(), 2)
        main_layout.addLayout(body_row, 3)

        main_layout.addWidget(self._build_log_panel(), 1)
        self._refresh_smart_button()

    def _build_top_bar(self) -> QFrame:
        top_bar = QFrame()
        top_bar.setObjectName("topBar")
        top_bar.setMinimumHeight(138)

        layout = QHBoxLayout(top_bar)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(18)

        title_box = QVBoxLayout()
        title_box.setSpacing(6)

        title = QLabel("智能家居控制中心")
        title.setObjectName("pageTitle")

        subtitle = QLabel("RK3399Pro 本地语音、门禁、灯光与环境监测中控面板")
        subtitle.setObjectName("pageSubtitle")

        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        title_box.addStretch()

        layout.addLayout(title_box, 1)

        clock_panel = QFrame()
        clock_panel.setObjectName("clockPanel")
        clock_panel.setMinimumWidth(380)
        clock_panel.setMinimumHeight(96)

        clock_layout = QVBoxLayout(clock_panel)
        clock_layout.setContentsMargins(16, 10, 16, 12)
        clock_layout.setSpacing(2)

        self.date_label = QLabel("")
        self.date_label.setObjectName("dateLabel")
        self.date_label.setAlignment(Qt.AlignCenter)

        self.clock_time_label = QLabel("")
        self.clock_time_label.setObjectName("clockTimeLabel")
        self.clock_time_label.setAlignment(Qt.AlignCenter)

        clock_layout.addWidget(self.date_label)
        clock_layout.addWidget(self.clock_time_label)
        layout.addWidget(clock_panel, 1, Qt.AlignCenter)

        right_box = QVBoxLayout()
        right_box.setSpacing(10)

        self.voice_status_label = QLabel("语音状态：待命")
        self.voice_status_label.setObjectName("voiceStatus")
        self.voice_status_label.setMinimumWidth(320)

        self.smart_btn = QPushButton("智能小智：关闭")
        self.smart_btn.setObjectName("smartBtn")
        self.smart_btn.setCursor(Qt.PointingHandCursor)
        self.smart_btn.clicked.connect(lambda checked=False: self._show_button_feedback(self.smart_btn))
        self.smart_btn.clicked.connect(self.on_smart_xiaozhi_clicked)

        self.settings_btn = QPushButton("设置")
        self.settings_btn.setObjectName("settingsBtn")
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.clicked.connect(lambda checked=False: self._show_button_feedback(self.settings_btn))
        self.settings_btn.clicked.connect(self.on_settings_clicked)

        top_button_row = QHBoxLayout()
        top_button_row.setSpacing(10)
        top_button_row.addWidget(self.smart_btn, 2)
        top_button_row.addWidget(self.settings_btn, 1)

        right_box.addWidget(self.voice_status_label)
        right_box.addLayout(top_button_row)

        layout.addLayout(right_box, 1)
        return top_bar

    def _build_control_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("controlPanel")

        outer = QVBoxLayout(panel)
        outer.setContentsMargins(16, 14, 16, 16)
        outer.setSpacing(12)

        title_row = QHBoxLayout()
        title = QLabel("设备控制")
        title.setObjectName("sectionTitle")
        hint = QLabel("大按钮适合触摸屏操作")
        hint.setObjectName("sectionHint")
        title_row.addWidget(title)
        title_row.addStretch()
        title_row.addWidget(hint)
        outer.addLayout(title_row)

        grid = QGridLayout()
        grid.setSpacing(12)

        self.living_light_btn = self._build_tile_button("客厅灯", "红灯 / 开关", "living_light.png")
        self.light_btn = self._build_tile_button("卧室灯", "黄灯 / 开关", "bedroom_light.png")
        self.bathroom_light_btn = self._build_tile_button("卫生间灯", "绿灯 / 开关", "bathroom_light.png")
        self.fan_btn = self._build_tile_button("风扇", "通风降温", "fan.png")
        self.door_btn = self._build_tile_button("指纹开门", "验证后开门", "door.png", "dangerTile")
        self.refresh_btn = self._build_tile_button("刷新状态", "同步设备信息", "refresh.png")
        self.face_btn = self._build_tile_button("人脸识别", "打开识别页面", "face.png", "primaryTile")
        self.register_btn = self._build_tile_button("用户注册", "新增人脸/指纹", "register.png", "primaryTile")
        self.voice_btn = self._build_tile_button("语音触发", "手动开始采集", "voice.png")
        self.security_btn = self._build_tile_button("安保模式", "未开启", "smart.png", "dangerTile")

        self.living_light_btn.clicked.connect(self.toggle_living_light)
        self.light_btn.clicked.connect(self.toggle_light)
        self.bathroom_light_btn.clicked.connect(self.toggle_bathroom_light)
        self.fan_btn.clicked.connect(self.toggle_fan)
        self.door_btn.clicked.connect(self.open_door)
        self.refresh_btn.clicked.connect(self.refresh_state)
        self.face_btn.clicked.connect(self.on_face_clicked)
        self.register_btn.clicked.connect(self.on_register_clicked)
        self.voice_btn.clicked.connect(self.on_voice_trigger_clicked)
        self.security_btn.clicked.connect(self.toggle_security_mode)

        buttons = [
            self.living_light_btn,
            self.light_btn,
            self.bathroom_light_btn,
            self.fan_btn,
            self.door_btn,
            self.refresh_btn,
            self.face_btn,
            self.register_btn,
            self.voice_btn,
            self.security_btn,
        ]

        for index, button in enumerate(buttons):
            grid.addWidget(button, index // 3, index % 3)

        outer.addLayout(grid, 1)
        return panel

    def _build_tile_button(self, title: str, subtitle: str, icon_name: str, object_name: str = "tileBtn") -> QPushButton:
        button = QPushButton("%s\n%s" % (title, subtitle))
        button.setObjectName(object_name)
        button.setCursor(Qt.PointingHandCursor)
        button.setIcon(QIcon(self._img("ui_v2/" + icon_name)))
        button.setIconSize(QSize(36, 36))
        button.setMinimumHeight(96)
        button.clicked.connect(lambda checked=False, target=button: self._show_button_feedback(target))
        return button

    def _build_info_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("infoPanel")

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)

        title = QLabel("状态总览")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        status_card, self.status_label = self._build_info_card("当前设备状态", "statusCard")
        sensor_card, self.sensor_label = self._build_info_card("环境与人体信息", "sensorCard")
        hotspot_card, self.hotspot_label = self._build_info_card("热点连接设备", "hotspotCard")

        layout.addWidget(status_card)
        layout.addWidget(sensor_card)
        layout.addWidget(hotspot_card)
        layout.addStretch()
        return panel

    def _build_log_panel(self) -> QFrame:
        log_frame = QFrame()
        log_frame.setObjectName("logFrame")

        layout = QVBoxLayout(log_frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        title = QLabel("系统日志")
        title.setObjectName("sectionTitle")
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)

        layout.addWidget(title)
        layout.addWidget(self.log_box)
        return log_frame

    def _build_info_card(self, title: str, object_name: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName(object_name)
        card.setMinimumHeight(96)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")

        value_label = QLabel("--")
        value_label.setObjectName("cardValue")
        value_label.setWordWrap(True)

        layout.addWidget(title_label)
        layout.addWidget(value_label)
        return card, value_label

    def _refresh_button_style(self, button: QPushButton) -> None:
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _show_button_feedback(self, button: QPushButton) -> None:
        if button is None:
            return
        try:
            button.setProperty("feedback", "active")
            self._refresh_button_style(button)
            QTimer.singleShot(360, lambda target=button: self._clear_button_feedback(target))
        except RuntimeError:
            return

    def _clear_button_feedback(self, button: QPushButton) -> None:
        try:
            button.setProperty("feedback", "")
            self._refresh_button_style(button)
        except RuntimeError:
            return

    def show_action_feedback(self, action_name: str) -> None:
        mapping = {
            "turn_on_living_light": (self.living_light_btn,),
            "turn_off_living_light": (self.living_light_btn,),
            "turn_on_bedroom_light": (self.light_btn,),
            "turn_off_bedroom_light": (self.light_btn,),
            "turn_on_bathroom_light": (self.bathroom_light_btn,),
            "turn_off_bathroom_light": (self.bathroom_light_btn,),
            "turn_on_light": (self.living_light_btn, self.light_btn, self.bathroom_light_btn),
            "turn_off_light": (self.living_light_btn, self.light_btn, self.bathroom_light_btn),
            "fan_on": (self.fan_btn,),
            "fan_off": (self.fan_btn,),
            "open_door": (self.door_btn,),
            "close_door": (self.door_btn,),
            "refresh_status": (self.refresh_btn,),
            "open_face_page": (self.face_btn,),
            "open_register_page": (self.register_btn,),
            "security_on": (self.security_btn,),
            "security_off": (self.security_btn,),
            "security_toggle": (self.security_btn,),
        }
        for button in mapping.get(action_name, ()):
            self._show_button_feedback(button)

    def _get_audio_io(self):
        return getattr(self.voice_service, "audio_io", None)

    def get_output_volume(self) -> int:
        audio_io = self._get_audio_io()
        getter = getattr(audio_io, "get_volume_percent", None)
        if callable(getter):
            self._output_volume_percent = int(getter())
        return self._output_volume_percent

    def set_output_volume(self, value: int, preview: bool = False) -> None:
        value = max(0, min(100, int(value)))
        audio_io = self._get_audio_io()
        setter = getattr(audio_io, "set_volume_percent", None)
        previous = self._output_volume_percent
        if callable(setter):
            value = int(setter(value))
        self._output_volume_percent = value
        if value != previous:
            self.append_log("播报音量已调整为 %d%%" % value)
        if preview:
            previewer = getattr(audio_io, "play_volume_preview", None)
            if callable(previewer):
                threading.Thread(target=previewer, daemon=True).start()

    def on_settings_clicked(self) -> None:
        dialog = SettingsDialog(self)
        dialog.exec_()

    def append_log(self, message: str) -> None:
        self.log_box.append(message)

    def run_on_ui_thread(self, fn) -> None:
        self.ui_task_signal.emit(fn)

    def _execute_ui_task(self, fn) -> None:
        try:
            fn()
        except Exception as exc:
            self.append_log(f"语音 UI 任务失败：{exc}")

    def _set_voice_status_text(self, text: str) -> None:
        self.voice_status_label.setText(text)

    def _update_clock_text(self) -> None:
        now = QDateTime.currentDateTime()
        self.date_label.setText(now.toString("yyyy年MM月dd日"))
        self.clock_time_label.setText(now.toString("HH:mm:ss"))

    def refresh_state(self) -> None:
        state = self.device_service.get_state()
        self.status_label.setText(self._format_device_state(state))
        self.append_log(f"刷新设备状态：{state}")

    @staticmethod
    def _format_device_state(state: dict) -> str:
        def label(key: str) -> str:
            return "开" if int(state.get(key, 0) or 0) else "关"

        return (
            "客厅灯：%s    卧室灯：%s    卫生间灯：%s\n"
            "门禁：%s    风扇：%s    蜂鸣器：%s"
            % (
                label("red"),
                label("yellow"),
                label("green"),
                label("door"),
                label("fan"),
                label("buzzer"),
            )
        )

    def is_security_mode_enabled(self) -> bool:
        return bool(self._security_mode_enabled)

    def set_security_mode(self, enabled: bool) -> bool:
        self._security_mode_enabled = bool(enabled)
        if not self._security_mode_enabled:
            self._security_alarm_last_ts = 0.0
        self._refresh_security_button()
        self.append_log("安保模式已%s" % ("开启" if self._security_mode_enabled else "关闭"))
        return self._security_mode_enabled

    def toggle_security_mode(self) -> bool:
        return self.set_security_mode(not self._security_mode_enabled)

    def _refresh_security_button(self) -> None:
        if not hasattr(self, "security_btn"):
            return
        if self._security_mode_enabled:
            self.security_btn.setText("安保模式\n警戒中")
            self.security_btn.setProperty("armed", "true")
        else:
            self.security_btn.setText("安保模式\n未开启")
            self.security_btn.setProperty("armed", "")
        self._refresh_button_style(self.security_btn)

    def _handle_security_alarm(self, body_detected: bool) -> None:
        if not self._security_mode_enabled or not body_detected:
            return

        now = time.monotonic()
        if now - self._security_alarm_last_ts < self._security_alarm_cooldown_seconds:
            return

        self._security_alarm_last_ts = now
        self.append_log("安保警报：检测到人体，正在播报非法闯入")
        speak_async = getattr(self.voice_service, "speak_async", None)
        if callable(speak_async):
            speak_async("非法闯入")
            return

        speak = getattr(self.voice_service, "speak", None)
        if callable(speak):
            threading.Thread(target=speak, args=("非法闯入",), daemon=True).start()

    def update_sensor_info(self) -> None:
        if self._sensor_refresh_busy:
            return
        self._sensor_refresh_busy = True
        threading.Thread(target=self._sensor_refresh_worker, daemon=True).start()

    def _sensor_refresh_worker(self) -> None:
        data = None
        sensor_error = ""
        hotspot_status = None
        hotspot_error = ""
        try:
            reader = getattr(self.sensor_service, "read_cached", None)
            data = reader() if callable(reader) else self.sensor_service.read_all()
        except Exception as exc:
            sensor_error = str(exc)

        if self.hotspot_service:
            try:
                hotspot_status = self.hotspot_service.read_status()
            except Exception as exc:
                hotspot_error = str(exc)

        self.run_on_ui_thread(
            lambda: self._finish_sensor_info_update(
                data,
                sensor_error,
                hotspot_status,
                hotspot_error,
            )
        )

    def _finish_sensor_info_update(
        self,
        data,
        sensor_error: str,
        hotspot_status,
        hotspot_error: str,
    ) -> None:
        self._sensor_refresh_busy = False
        if sensor_error:
            self.sensor_label.setText("传感器读取失败：%s" % sensor_error)
            self.append_log("传感器读取失败：%s" % sensor_error)
        elif data is not None:
            self._render_sensor_info(data)

        if not self.hotspot_service:
            self.hotspot_label.setText("热点信息不可用")
        elif hotspot_error:
            self.hotspot_label.setText("热点信息读取失败：%s" % hotspot_error)
        elif hotspot_status is not None:
            self.hotspot_label.setText(self.hotspot_service.format_status_text(hotspot_status))

    def _render_sensor_info(self, data) -> None:
        body_text = "有人" if data.body_detected else "无人"
        temperature_text = "%.1f ℃" % data.temperature if data.temperature is not None else "-- ℃"
        self.sensor_label.setText(
            "光照：%s lx    温度：%s\n湿度：%s%%    人体：%s"
            % (data.light, temperature_text, data.humidity, body_text)
        )
        self.append_log("已更新传感器数据")
        self._handle_security_alarm(data.body_detected)

    def update_hotspot_info(self) -> None:
        if not self.hotspot_service:
            self.hotspot_label.setText("热点信息不可用")
            return
        if self._hotspot_refresh_busy:
            return
        self._hotspot_refresh_busy = True
        threading.Thread(target=self._hotspot_refresh_worker, daemon=True).start()

    def _hotspot_refresh_worker(self) -> None:
        status = None
        error = ""
        try:
            status = self.hotspot_service.read_status()
        except Exception as exc:
            error = str(exc)
        self.run_on_ui_thread(lambda: self._finish_hotspot_info_update(status, error))

    def _finish_hotspot_info_update(self, status, error: str) -> None:
        self._hotspot_refresh_busy = False
        if error:
            self.hotspot_label.setText("热点信息读取失败：%s" % error)
        elif status is not None:
            self.hotspot_label.setText(self.hotspot_service.format_status_text(status))

    def toggle_living_light(self) -> None:
        state = self.device_service.get_state()
        if state.get("red", 0) == 0:
            self.device_service.turn_on_red()
            self.append_log("已打开客厅灯")
        else:
            self.device_service.turn_off_red()
            self.append_log("已关闭客厅灯")
        self.refresh_state()

    def toggle_light(self) -> None:
        state = self.device_service.get_state()
        if state.get("yellow", 0) == 0:
            self.device_service.turn_on_yellow()
            self.append_log("已打开卧室灯")
        else:
            self.device_service.turn_off_yellow()
            self.append_log("已关闭卧室灯")
        self.refresh_state()

    def toggle_bathroom_light(self) -> None:
        state = self.device_service.get_state()
        if state.get("green", 0) == 0:
            self.device_service.turn_on_green()
            self.append_log("已打开卫生间灯")
        else:
            self.device_service.turn_off_green()
            self.append_log("已关闭卫生间灯")
        self.refresh_state()

    def open_door(self) -> None:
        if self._fingerprint_busy:
            self.append_log("指纹验证正在进行，请稍等")
            return

        self._fingerprint_busy = True
        self.door_btn.setEnabled(False)
        self.append_log("开始指纹验证...")
        threading.Thread(target=self._fingerprint_verify_worker, daemon=True).start()

    def _fingerprint_verify_worker(self) -> None:
        try:
            ok, finger_id, score = self.fingerprint_service.verify()
            user = self.auth_service.login_by_fingerprint(finger_id) if ok else None
            self.run_on_ui_thread(lambda: self._finish_fingerprint_verify(ok, finger_id, score, user))
        except Exception as exc:
            self.run_on_ui_thread(lambda: self._finish_fingerprint_verify(False, None, None, None, str(exc)))

    def _finish_fingerprint_verify(self, ok, finger_id, score, user, error: str = "") -> None:
        self._fingerprint_busy = False
        self.door_btn.setEnabled(True)
        if error:
            self.append_log("指纹验证异常：%s" % error)
            return
        if not ok:
            self.append_log("指纹识别失败，拒绝开门")
            return
        if user:
            self.append_log(
                f"指纹识别成功：用户={user['username']}，角色={user['role']}，模板ID={finger_id}，分数={score}"
            )
            self.refresh_state()
            QTimer.singleShot(3000, self.close_door)
        else:
            self.append_log("指纹模板存在，但数据库中未匹配到用户")

    def close_door(self) -> None:
        self.device_service.close_door()
        self.append_log("门已自动关闭")
        self.refresh_state()

    def toggle_fan(self) -> None:
        state = self.device_service.get_state()
        if state.get("fan", 0) == 0:
            self.device_service.fan_on()
            self.append_log("已打开风扇")
        else:
            self.device_service.fan_off()
            self.append_log("已关闭风扇")
        self.refresh_state()

    def on_register_clicked(self) -> None:
        page = self._show_single_child_window(
            "register_page",
            lambda: RegisterPage(
                face_service=self.face_service,
                fingerprint_service=self.fingerprint_service,
            ),
        )
        if page:
            self.append_log("已打开注册页面")

    def on_face_clicked(self) -> None:
        page = self._show_single_child_window(
            "login_page",
            lambda: LoginPage(auth_service=self.auth_service, camera_index=0),
        )
        if page:
            self.append_log("已打开人脸识别页面")

    def close_register_page(self) -> bool:
        return self._close_child_window("register_page", "注册页面")

    def close_face_page(self) -> bool:
        return self._close_child_window("login_page", "人脸识别页面")

    def close_child_pages(self) -> bool:
        closed_face = self.close_face_page()
        closed_register = self.close_register_page()
        self.raise_()
        self.activateWindow()
        return closed_face or closed_register

    def _show_single_child_window(self, attr_name: str, factory):
        page = getattr(self, attr_name, None)
        if page is not None:
            try:
                if page.isVisible():
                    page.showNormal()
                    page.raise_()
                    page.activateWindow()
                    return page
            except RuntimeError:
                setattr(self, attr_name, None)

        page = factory()
        page.setAttribute(Qt.WA_DeleteOnClose, True)
        page.destroyed.connect(lambda _=None, name=attr_name: setattr(self, name, None))
        setattr(self, attr_name, page)
        page.show()
        page.raise_()
        page.activateWindow()
        return page

    def _close_child_window(self, attr_name: str, label: str) -> bool:
        page = getattr(self, attr_name, None)
        if page is None:
            self.append_log(f"{label}未打开")
            return False

        try:
            page.close()
        except RuntimeError:
            setattr(self, attr_name, None)
            return False

        setattr(self, attr_name, None)
        self.append_log(f"已关闭{label}")
        return True

    def on_voice_trigger_clicked(self) -> None:
        self.append_log("开始语音采集...")
        threading.Thread(target=self.voice_service.trigger_once, daemon=True).start()

    def _get_llm_client(self):
        router = getattr(self.voice_service, "command_router", None)
        return getattr(router, "llm_client", None)

    def _refresh_smart_button(self) -> None:
        if not hasattr(self, "smart_btn"):
            return

        llm_client = self._get_llm_client()
        if llm_client is None or not getattr(llm_client, "available", False):
            self.smart_btn.setText("智能小智：未启用")
            self.smart_btn.setEnabled(False)
            return

        self.smart_btn.setEnabled(not self._llm_starting)
        if self._llm_starting:
            self.smart_btn.setText("智能小智：启动中")
        elif getattr(llm_client, "enabled", False):
            self.smart_btn.setText("智能小智：已开启")
        else:
            self.smart_btn.setText("智能小智：关闭")

    def on_smart_xiaozhi_clicked(self) -> None:
        llm_client = self._get_llm_client()
        if llm_client is None:
            self.append_log("智能小智未配置")
            return

        if getattr(llm_client, "enabled", False):
            deactivate = getattr(llm_client, "deactivate", None)
            if callable(deactivate):
                deactivate(stop_service=True)
            else:
                llm_client.enabled = False
            self.append_log("已关闭智能小智，大模型服务正在停止")
            self._refresh_smart_button()
            return

        if self._llm_starting:
            return

        self._llm_starting = True
        self._refresh_smart_button()
        self.append_log("正在启动智能小智，大模型加载需要一点时间")
        threading.Thread(target=self._start_smart_xiaozhi_worker, daemon=True).start()

    def _start_smart_xiaozhi_worker(self) -> None:
        llm_client = self._get_llm_client()
        error = ""
        ok = False
        try:
            activate = getattr(llm_client, "activate", None)
            ok = bool(activate(wait=True)) if callable(activate) else False
        except Exception as exc:
            error = str(exc)

        def finish() -> None:
            self._llm_starting = False
            if ok:
                self.append_log("智能小智已开启，可以进行闲聊和项目问答")
            elif error:
                self.append_log(f"智能小智启动失败：{error}")
            else:
                self.append_log("智能小智启动失败，请检查离线大模型服务")
            self._refresh_smart_button()

        self.run_on_ui_thread(finish)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self.voice_service.stop()
        except Exception:
            pass
        super().closeEvent(event)
