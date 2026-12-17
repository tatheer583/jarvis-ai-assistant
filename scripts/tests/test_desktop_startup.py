"""Exercise the PyQt desktop without opening a microphone or controlling Windows."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication

from Backend.Config import Config
from Backend.Controller import Controller
from Frontend.GUI import MainWindow
import Main


class DesktopStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Config(Path(folder.name))
        self.config.update({"search_roots": [], "speech_enabled": False})
        self.controller = Controller(self.config)
        self.addCleanup(self.controller.close)
        self.window = MainWindow(self.config, self.controller, preview=True)
        self.addCleanup(self.window.close)

    def test_no_listen_reaches_desktop_without_changing_preferences(self):
        with patch("sys.argv", ["Main.py", "--no-listen"]), \
             patch("Main.configure_runtime", return_value=self.config), \
             patch("Frontend.GUI.GraphicalUserInterface", return_value=0) as launch:
            self.assertEqual(Main.main(), 0)
            launch.assert_called_once_with(self.config, no_listen=True)
        with patch.object(self.controller.voice, "set_enabled") as enable, \
             patch.object(self.controller.speaker, "say") as say:
            self.controller.start(no_listen=True)
            enable.assert_not_called()
            say.assert_not_called()
        self.assertTrue(self.config.settings.listen_on_startup)
        self.assertFalse(self.window.mic_button.isChecked())

    def test_window_receives_startup_mic_state(self):
        with patch.object(self.controller.voice, "set_enabled",
                          side_effect=self.controller.voice.on_enabled):
            self.controller.start()
        self.assertTrue(self.window.mic_button.isChecked())
        self.assertEqual(self.window.mic_button.text(), "Pause microphone")

    def test_progress_is_replaced_by_one_final_reply(self):
        emit = self.controller._event
        emit("message", {"role": "user", "content": "Question"})
        before = self.window.chat.toPlainText()
        emit("reply_progress", {"content": "Partial"})
        self.assertIn("Partial", self.window.chat.toPlainText())
        emit("reply_progress", {"content": "Answer <1>\nsecond line"})
        self.assertNotIn("Partial", self.window.chat.toPlainText())
        emit("message", {"role": "assistant", "content": "Answer <1>\nsecond line"})
        self.assertEqual(self.window.chat.toPlainText(), before + "\nJARVIS\nAnswer <1>\nsecond line")

    def test_stop_clears_partial_without_erasing_history(self):
        before = self.window.chat.toPlainText()
        self.controller._event("reply_progress", {"content": "Partial"})
        self.window.stop_speech()
        self.assertEqual(self.window.chat.toPlainText(), before)
        self.assertIn("paused", self.window.status_label.text())

    def test_busy_enter_keeps_draft_for_retry(self):
        self.controller.busy.set()
        self.window.input.setText("next question")
        self.window.input.returnPressed.emit()
        self.assertEqual(self.window.input.text(), "next question")
        self.assertIn("in progress", self.window.status_label.text())
