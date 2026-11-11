from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from typing import List, Optional


class OnScreenKeyboard(QDialog):
    def __init__(self, target: QLineEdit, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.target = target
        self.shift_enabled = False

        self.setWindowTitle("输入用户名")
        self.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setModal(False)
        self.setFixedSize(720, 300)

        self.preview = QLineEdit(self)
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(42)

        self.key_buttons: List[QPushButton] = []
        self._init_ui()
        self._sync_preview()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(10)
        main_layout.addWidget(self.preview)

        grid = QGridLayout()
        grid.setSpacing(6)
        main_layout.addLayout(grid)

        rows = [
            list("1234567890"),
            list("qwertyuiop"),
            list("asdfghjkl"),
            list("zxcvbnm"),
        ]
        for row_index, row in enumerate(rows):
            offset = 0 if row_index < 2 else 1
            for col_index, key in enumerate(row):
                button = self._make_key_button(key)
                grid.addWidget(button, row_index, col_index + offset)
                self.key_buttons.append(button)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        main_layout.addLayout(action_row)

        actions = [
            ("大小写", self._toggle_shift),
            ("空格", lambda: self._insert_text(" ")),
            ("退格", self._backspace),
            ("清空", self._clear),
            ("完成", self.hide),
        ]
        for text, slot in actions:
            button = QPushButton(text)
            button.setMinimumHeight(42)
            button.clicked.connect(slot)
            action_row.addWidget(button)

        self.setStyleSheet(
            """
            QDialog {
                background: #F5F7FA;
            }
            QLineEdit {
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 18px;
                background: white;
            }
            QPushButton {
                min-height: 38px;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                background: white;
                font-size: 16px;
            }
            QPushButton:pressed {
                background: #DBEAFE;
            }
            """
        )

    def _make_key_button(self, key: str) -> QPushButton:
        button = QPushButton(key)
        button.clicked.connect(lambda _checked=False, value=key: self._insert_key(value))
        return button

    def _insert_key(self, key: str) -> None:
        value = key.upper() if self.shift_enabled and key.isalpha() else key
        self._insert_text(value)

    def _insert_text(self, text: str) -> None:
        self.target.insert(text)
        self._sync_preview()

    def _backspace(self) -> None:
        self.target.backspace()
        self._sync_preview()

    def _clear(self) -> None:
        self.target.clear()
        self._sync_preview()

    def _toggle_shift(self) -> None:
        self.shift_enabled = not self.shift_enabled
        for button in self.key_buttons:
            key = button.text()
            if key.isalpha():
                button.setText(key.upper() if self.shift_enabled else key.lower())

    def _sync_preview(self) -> None:
        self.preview.setText(self.target.text())

    def showEvent(self, event) -> None:  # type: ignore[override]
        self._sync_preview()
        super().showEvent(event)
