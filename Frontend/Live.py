"""Floating live session and mouse-transparent Windows annotations."""
import ctypes
import os
import time
import threading

from PyQt5.QtCore import Qt, QTimer, QRectF, QPoint, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QCursor
from PyQt5.QtWidgets import (QApplication, QWidget, QFrame, QVBoxLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QPlainTextEdit)
from Frontend.theme import STYLE

COLORS = {"mint": "#6ee7cf", "blue": "#79baff", "gold": "#ffd173", "pink": "#ff9eca"}


class Annotation(QWidget):
    def __init__(self, screen, marks, grid, color):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(screen.geometry())
        self.winId()
        self.windowHandle().setScreen(screen)
        self.setGeometry(screen.geometry())
        self.scale = screen.devicePixelRatio()
        self.origin = screen.geometry().topLeft()
        if os.name == "nt" and QApplication.platformName() == "windows":
            import win32api
            for monitor, _, bounds in win32api.EnumDisplayMonitors():
                if win32api.GetMonitorInfo(monitor)["Device"] == screen.name():
                    self.origin = QPoint(bounds[0], bounds[1])
                    break
        self.marks, self.grid, self.color = marks, grid, color

    def _rect(self, bounds):
        x, y, r, b = bounds
        return QRectF((x-self.origin.x())/self.scale, (y-self.origin.y())/self.scale,
                      (r-x)/self.scale, (b-y)/self.scale)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = QColor(self.color)
        font = p.font()
        font.setBold(True)
        font.setPixelSize(13)
        p.setFont(font)
        regions = [(self._rect(m["bounds"]), m["index"]) for m in self.marks]
        if self.grid:
            r = self._rect(self.grid["bounds"])
            w, h = r.width()/3, r.height()/3
            regions = [(QRectF(r.x()+i%3*w, r.y()+i//3*h, w, h), i+1) for i in range(9)]
        for rect, number in regions:
            if not rect.intersects(QRectF(self.rect())):
                continue
            p.setPen(QPen(QColor(5, 15, 23, 155), 5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QPen(accent, 2))
            p.drawRoundedRect(rect, 4, 4)
            center = rect.center() if self.grid else rect.topLeft()
            x = max(1, min(self.width()-27, center.x()-13))
            y = max(1, min(self.height()-25, center.y()-12))
            tag = QRectF(x, y, 26, 24)
            p.setPen(QPen(QColor("#09211d"), 1))
            p.setBrush(accent)
            p.drawRoundedRect(tag, 8, 8)
            p.drawText(tag, Qt.AlignCenter, str(number))


class LiveBar(QFrame):
    sample_ready = pyqtSignal(object, str)

    def __init__(self, host):
        super().__init__(host, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.host = host
        self.controller = host.controller
        self.setWindowTitle("Jarvis · Live session")
        self.setObjectName("Live")
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE + """
            QFrame#Live { background: #101b29; border: 1px solid #416771; border-radius: 14px; }
            QFrame#Live QPushButton { padding: 6px 10px; font-size: 12px; }
            QPushButton#End { color: #ffb7ae; background: #39222a; border-color: #753f4d; }
            QPushButton:checked { color: #6ee7cf; background: #16403e; }
            QLabel#Target { color: #b8cbe1; font-size: 12px; }
            QPlainTextEdit { background: transparent; border: none; font-size: 14px; color: #e9f1fa; }
            QLineEdit { font-size: 13px; padding: 8px; }
        """)
        self.setFixedWidth(512)
        self.color = COLORS["mint"]
        self.overlays = []
        self.expires = self.last_escape = 0
        self.escape_down = False
        self.drag = self.pointer = None
        self.action = ""
        self.watch_cancel = threading.Event()
        self.watch_cancel.set()
        self.watch_hwnd = 0
        self.watch_worker = None
        self.next_read = 0
        self.sample_ready.connect(self._display_sample)
        self.replacement = None
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)
        panel = QVBoxLayout(self)
        panel.setContentsMargins(15, 12, 15, 14)
        panel.setSpacing(9)
        header = QHBoxLayout()
        self.badge = QLabel("●  LIVE")
        self.badge.setObjectName("Eyebrow")
        self.target = QLabel("Select an app")
        self.target.setTextFormat(Qt.PlainText)
        self.target.setObjectName("Target")
        self.target.setMinimumWidth(0)
        self.target.setAttribute(Qt.WA_TransparentForMouseEvents)
        header.addWidget(self.badge)
        header.addWidget(self.target, 1)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.interrupt)
        header.addWidget(self.stop)
        end = QPushButton("End session")
        end.setObjectName("End")
        end.clicked.connect(lambda: self.finish())
        header.addWidget(end)
        panel.addLayout(header)
        self.reply = QPlainTextEdit()
        self.reply.setReadOnly(True)
        self.reply.setFixedHeight(64)
        self.reply.setAccessibleName("Live reply")
        panel.addWidget(self.reply)
        tools = QHBoxLayout()
        for title, command in [("Labels", "show labels"), ("Read", "read screen"), ("Grid", "show grid")]:
            b = QPushButton(title)
            b.clicked.connect(lambda _, text=command: self.send(text))
            tools.addWidget(b)
        self.watch = QPushButton("Watch")
        self.watch.setToolTip("Refresh text from this window every 3 seconds until you stop or switch apps")
        self.watch.setCheckable(True)
        self.watch.toggled.connect(self._watch)
        tools.addWidget(self.watch)
        tools.addStretch()
        self.mic = QPushButton("Mic off")
        self.mic.setCheckable(True)
        self.mic.clicked.connect(self._mic)
        tools.addWidget(self.mic)
        self.audio = QPushButton("Voice replies")
        self.audio.setCheckable(True)
        self.audio.clicked.connect(self._audio)
        tools.addWidget(self.audio)
        panel.addLayout(tools)
        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setFixedHeight(112)
        self.transcript.setAccessibleName("Live text from watched window")
        self.transcript.hide()
        panel.addWidget(self.transcript)
        compose = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Try “highlight Save” or “guide me to print”")
        self.input.setMaxLength(12000)
        self.input.returnPressed.connect(self.send)
        compose.addWidget(self.input, 1)
        submit = QPushButton("Send")
        submit.setObjectName("Primary")
        submit.clicked.connect(lambda: self.send())
        compose.addWidget(submit)
        panel.addLayout(compose)
        self.hint = QLabel("Drag the top bar to move   ·   Press Esc twice to end")
        self.hint.setObjectName("Target")
        panel.addWidget(self.hint)
        self.adjustSize()
        if self.controller:
            self.controller.mic_changed.connect(self.mic_state)
            self.controller.busy_changed.connect(self.busy)
            self.controller.reply_progress.connect(self.progress)
            self.controller.live_step.connect(self.step)
            self.controller.result.connect(self.result)
            self.controller.status.connect(self.status)

    def start(self):
        if self.controller:
            if self.controller.busy.is_set():
                self.host.set_status("Finish or stop the current command before starting a live session.")
                return
            self.controller.assistant.screen.start()
            self.mic_state(self.controller.voice.enabled.is_set())
            self.audio.setChecked(self.controller.config.settings.speech_enabled)
            self._audio(self.audio.isChecked())
        self.reply.setPlainText("Select an app. Choose Labels to number its controls or Watch to refresh its text every 3 seconds.")
        self.host.hide()
        area = (QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()).availableGeometry()
        self.move(area.center().x() - self.width()//2, area.bottom() - self.height() - 22)
        self.last_escape = 0
        self.escape_down = False
        self.show()
        self.timer.start()

    def finish(self, restore=True):
        self.timer.stop()
        self.watch.setChecked(False)
        self.replacement = None
        self.clear()
        self.hide()
        self.input.clear()
        self.reply.clear()
        self.target.setText("Select an app")
        if self.controller:
            self.controller.assistant.screen.end()
            self.controller.runtime.text_only = False
            self.controller.stop()
        if restore:
            self.host.showNormal()
            self.host.raise_()
            self.host.activateWindow()

    def closeEvent(self, event):
        self.finish()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = event.globalPos() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.move(event.globalPos() - self.drag)

    def mouseReleaseEvent(self, event):
        self.drag = None

    def _watch(self, enabled):
        self.watch_cancel.set()
        self.transcript.clear()
        if enabled:
            hwnd = self.controller.assistant.desktop.last_external_window if self.controller else 0
            if not hwnd:
                self.watch.setChecked(False)
                self.reply.setPlainText("Select a window, then choose Watch.")
                return
            self.watch_hwnd = hwnd
            self.watch_cancel = threading.Event()
            self.next_read = 0
            self.transcript.setPlainText("Reading this window locally every 3 seconds…")
        bottom = self.geometry().bottom()
        self.watch.setText("Watching" if enabled else "Watch")
        self.transcript.setVisible(enabled)
        self.adjustSize()
        self.move(self.x(), max(self.screen().availableGeometry().top(), bottom - self.height() + 1))

    def _sample(self, hwnd):
        if self.watch_cancel.is_set():
            return
        if not hwnd or hwnd != self.watch_hwnd:
            self.watch.setChecked(False)
            self.reply.setPlainText("Watch ended because you changed windows.")
            return
        if (self.controller.busy.is_set() or time.monotonic() < self.next_read
                or self.watch_worker and self.watch_worker.is_alive()):
            return
        self.next_read = time.monotonic() + 3
        cancel = self.watch_cancel

        def read():
            try:
                text = self.controller.services.watch_window(hwnd, cancel)
            except Exception:
                text = "Window unavailable. Check your Windows OCR language pack."
            if not cancel.is_set():
                self.sample_ready.emit(cancel, text)

        self.watch_worker = threading.Thread(target=read, name="JarvisWindowOCR", daemon=True)
        self.watch_worker.start()

    def _display_sample(self, cancel, text):
        if cancel is self.watch_cancel and not cancel.is_set():
            value = text or "No readable text in this window."
            if self.transcript.toPlainText() != value:
                self.transcript.setPlainText(value)

    def _mic(self, enabled):
        if self.controller:
            self.controller.speaker.stop()
            self.controller.voice.set_enabled(enabled)

    def _audio(self, enabled):
        if self.controller:
            self.controller.runtime.text_only = not enabled
            if not enabled:
                self.controller.speaker.stop()

    def mic_state(self, enabled):
        self.mic.setChecked(enabled)
        self.mic.setText("Mic on" if enabled else "Mic off")
        wake = self.host.config.settings.wake_word
        self.hint.setText((f'Say “{wake}, show labels”' if enabled else "Drag the top bar to move") +
                          "   ·   Press Esc twice to end")

    def send(self, text=None):
        command = (text or self.input.text()).strip()
        if not command or not self.controller:
            return
        if self.controller.busy.is_set():
            self.controller.runtime.stop()
            self.replacement = command
            self.reply.setPlainText("Switching requests…")
            QTimer.singleShot(0, self._resume)
        elif not self.controller.submit(command):
            return
        if text is None:
            self.input.clear()

    def _resume(self):
        if self.replacement and self.isVisible() and not self.controller.busy.is_set():
            command, self.replacement = self.replacement, None
            self.send(command)

    def clear(self):
        for overlay in self.overlays:
            overlay.hide()
            overlay.deleteLater()
        self.overlays.clear()
        self.expires = 0

    def interrupt(self):
        self.replacement = None
        self.pointer = None
        self.clear()
        if self.controller:
            self.controller.stop()
        self.reply.setPlainText("Stopped. You have control. Type another request or switch the mic back on.")

    def busy(self, value):
        self.pointer = None
        if not value:
            self.action = ""
            self.badge.setText("●  LIVE")
            self._resume()

    def step(self, data):
        if not self.isVisible():
            return
        if not self.controller.busy.is_set():
            return
        self.action = data["action"]
        self.badge.setText(f'●  {data["step"]}/{data["count"]}')
        self.reply.setPlainText("Working on " + self.action.replace("_", " ") + "…")
        self.pointer = QCursor.pos() if self.action not in {"mouse", "grid", "click_control"} else None

    def status(self, message):
        if self.isVisible() and not self.controller.busy.is_set() and not message.startswith(("Ready", "Listening for")):
            self.hint.setText(self.fontMetrics().elidedText(message, Qt.ElideRight, 430))

    def progress(self, text):
        if self.isVisible() and text:
            self.reply.setPlainText(text)

    def result(self, result):
        if not self.isVisible():
            return
        data = result.data or {}
        if data.get("end_session"):
            self.finish()
            return
        if result.message == 'Stop requested.':
            self.watch.setChecked(False)
            self.replacement = None
        self.reply.setPlainText(result.message)
        items = data.get("results") or [result.to_dict()]
        for item in items:
            payload = item.get("data") or {}
            if "color" in payload:
                self.color = COLORS.get(payload["color"], COLORS["mint"])
                for overlay in self.overlays:
                    overlay.color = self.color
                    overlay.update()
                continue
            self.clear()
            marks = payload.get("marks", [])
            grid = payload.get("grid")
            if marks or grid:
                self.expires = payload.get("expires", 0)
                for screen in QApplication.screens():
                    overlay = Annotation(screen, marks, grid, self.color)
                    self.overlays.append(overlay)
                    overlay.show()

    def _tick(self):
        if not self.controller:
            return
        if os.name == "nt":
            pressed = bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
            if pressed and not self.escape_down:
                now = time.monotonic()
                if now - self.last_escape <= 0.65:
                    self.finish()
                    return
                self.last_escape = now
            self.escape_down = pressed
        if (self.pointer is not None and self.controller.busy.is_set()
                and (QCursor.pos() - self.pointer).manhattanLength() > 14):
            self.interrupt()
        hwnd = self.controller.assistant.desktop.last_external_window
        self._sample(hwnd)
        if self.expires and (time.monotonic() >= self.expires or hwnd != self.controller.assistant.screen.hwnd):
            self.controller.assistant.screen.labels = ()
            self.clear()
        if os.name == "nt":
            import win32gui
            try:
                title = win32gui.GetWindowText(hwnd) if hwnd else ""
            except Exception:
                title = ""
            self.target.setText(self.target.fontMetrics().elidedText(title or "Select an app", Qt.ElideRight, 178))
