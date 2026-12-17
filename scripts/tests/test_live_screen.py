"""Exercise live commands without inspecting the real desktop."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from Backend.ActionResult import ActionResult
from Backend.Assistant import Assistant
from Backend.Config import Config
from Backend.Commands import parse_command, parse_commands
from Backend.LiveScreen import Control
from Backend.Permissions import ExecutionContext
from Backend.Tasks import CancellationToken


class ScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desktop = Mock(last_external_window=11)
        self.brain = Mock()
        self.engine = Assistant(Config(Path(tmp.name)), desktop=self.desktop, brain=self.brain)
        self.screen = self.engine.screen
        self.reader = self.screen.reader = Mock()
        self.save = Control("Save", "Button", (10, 20, 80, 55), (1, 2))
        self.other = Control("Save as", "Button", (100, 20, 200, 55), (1, 3))
        self.reader.controls.return_value = [self.save, self.other]
        self.reader.read.return_value = [Control("secret sample", "OCR", (1, 2, 3, 4))]
        self.screen.start()

    def test_explicit_session_and_permission_required(self):
        self.screen.end()
        self.assertFalse(self.engine.handle("read screen"))
        self.screen.start()
        result = self.engine.handle("read screen", context=ExecutionContext("untrusted"))
        self.assertEqual(result.error, "permission_denied")
        self.reader.read.assert_not_called()

    def test_labels_are_single_use_bound_to_target(self):
        result = self.engine.handle("Jarvis, show labels", source="voice")
        self.assertEqual(len(result.data["marks"]), 2)
        self.assertTrue(self.engine.handle("click label two"))
        self.reader.activate.assert_called_once_with(11, self.other)
        self.assertFalse(self.engine.handle("click label 2"))
        self.assertEqual(self.reader.activate.call_count, 1)

    def test_wrong_window_expired_and_stopped(self):
        for cause in ("window", "timeout", "stop", "unrelated"):
            self.desktop.last_external_window = 11
            self.engine.handle("show labels")
            if cause == "window":
                self.desktop.last_external_window = 22
            elif cause == "timeout":
                self.screen.expires = time.monotonic() - 1
            elif cause == "unrelated":
                self.engine.handle("what time is it")
            else:
                self.engine.stop()
            self.assertFalse(self.engine.handle("click label one"))
        self.reader.activate.assert_not_called()

    def test_exact_match_and_ocr_fallback(self):
        result = self.engine.handle("highlight the Save button")
        self.assertEqual(result.data["marks"], [{"index": 1, "bounds": [10, 20, 80, 55]}])
        self.reader.read.assert_not_called()
        self.assertTrue(self.engine.handle("circle secret"))
        self.assertFalse(self.engine.handle("click label 1"))
        self.reader.activate.assert_not_called()

    def test_session_data_is_not_saved_or_executed(self):
        self.brain.reply.return_value = "click label one"
        self.assertEqual(self.engine.handle("read screen").message, "secret sample")
        result = self.engine.handle("ask screen what is the sample and then open notepad")
        self.assertEqual(result.message, "click label one")
        self.assertIn("secret sample", self.brain.reply.call_args.args[0])
        self.assertEqual(self.engine.store.history(20), [])
        self.assertNotIn("secret sample", str(self.engine.audit.recent()))
        self.reader.activate.assert_not_called()
        self.desktop.open_app.assert_not_called()

    def test_guide_refreshes_controls_and_forgets_goal(self):
        self.brain.reply.return_value = "Save"
        self.assertIn("label 1 (Save)", self.engine.handle("guide me to save and then close the file").message)
        self.brain.reply.return_value = "2. Save"
        self.assertIn("couldn't identify", self.engine.handle("next step").message)
        self.reader.controls.return_value = [self.other]
        self.assertEqual(len(self.engine.handle("next step").data["marks"]), 1)
        self.assertEqual(self.reader.controls.call_count, 3)
        self.assertTrue(self.engine.handle("end live session"))
        self.assertFalse(self.screen.active)
        self.screen.start()
        self.assertFalse(self.engine.handle("next step"))

    def test_cancel_mid_scan_prevents_labels(self):
        token = CancellationToken()
        def cancel(_):
            token.cancel()
            return [self.save]
        self.reader.controls.side_effect = cancel
        self.assertEqual(self.engine.handle("show labels", token=token).error, "cancelled")
        self.assertFalse(self.screen.labels)

    def test_chains_wait_for_verified_destination(self):
        self.desktop.open_app.return_value = ActionResult.ok("open", "OK")
        self.desktop.type_text.return_value = ActionResult.ok("type", "OK")
        self.desktop.matching_windows.return_value = [{"hwnd": 11}]
        self.assertTrue(self.engine.handle("open notepad then type hello"))
        self.desktop.type_text.assert_called_once_with("hello")
        with patch.object(self.engine, "_wait_for_app", return_value=False):
            self.assertFalse(self.engine.handle("open notepad then type secret"))
        self.desktop.type_text.assert_called_once_with("hello")
        self.desktop.open_app.return_value = ActionResult.fail("open", "No")
        self.assertFalse(self.engine.handle("open notepad then type secret"))
        self.desktop.type_text.assert_called_once_with("hello")

    def test_grammar_keeps_existing_grid_and_literal_text(self):
        self.assertEqual(parse_command("click five").action, "grid")
        self.assertEqual(parse_command("click label twenty-three").target, "23")
        self.assertEqual(parse_command("change highlight color to blue").target, "blue")
        self.assertEqual(parse_command("click the Save button").action, "click_control")
        self.assertEqual(len(parse_commands("type hello then show labels")), 1)
        self.assertEqual(len(parse_commands("focus calculator then show labels")), 2)


class LiveBarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt5.QtWidgets import QApplication
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from Frontend.GUI import MainWindow
        from Backend.Controller import Controller
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cfg = Config(Path(folder.name))
        cfg.update({"search_roots": [], "speech_enabled": False})
        self.controller = Controller(cfg)
        self.addCleanup(self.controller.close)
        self.window = MainWindow(cfg, self.controller, preview=True)
        self.addCleanup(self.window.close)
        self.window.show()
        self.window.live_button.click()
        self.bar = self.window.live

    def test_screen_result_and_exit(self):
        self.assertTrue(self.bar.isVisible())
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.controller.runtime.text_only)
        self.bar.result(ActionResult.ok("screen", "Visible", marks=[{"index": 1, "bounds": [1, 2, 3, 4]}]))
        self.assertTrue(self.bar.overlays)
        self.bar.result(ActionResult.ok("screen", "Cleared", marks=[]))
        self.assertFalse(self.bar.overlays)
        self.bar.finish()
        self.assertFalse(self.controller.assistant.screen.active)
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.controller.runtime.text_only)
        self.assertFalse(self.bar.reply.toPlainText())

    def test_voice_and_typed_screen_text_stays_in_bar(self):
        desktop = self.controller.assistant.desktop
        reader = self.controller.assistant.screen.reader = Mock()
        reader.read.return_value = [Control("test private text", "OCR", (1, 2, 3, 4))]
        with patch.object(desktop, "remember_foreground"):
            desktop.last_external_window = 111
            for source in ("voice", "qt"):
                self.bar.reply.clear()
                self.assertTrue(self.controller.submit("read screen", source))
                deadline = time.monotonic() + 4
                while self.controller.busy.is_set() and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.app.processEvents()
                self.assertIn("test private text", self.bar.reply.toPlainText())
                self.assertNotIn("test private text", self.window.chat.toPlainText())

    def test_watch_is_pinned_and_drops_late_results(self):
        desktop = self.controller.assistant.desktop
        reader = self.controller.assistant.screen.reader = Mock()
        reader.read.return_value = [Control("pinned", "OCR", (1, 2, 3, 4))]
        with patch.object(desktop, "remember_foreground"):
            desktop.last_external_window = 111
            self.bar.watch.click()
            cancel = self.bar.watch_cancel
            self.bar._sample(111)
            self.bar.watch_worker.join(3)
            self.app.processEvents()
            self.assertIn("pinned", self.bar.transcript.toPlainText())
            self.bar._sample(222)
            self.assertFalse(self.bar.watch.isChecked())
            self.assertTrue(cancel.is_set())
            self.bar._display_sample(cancel, "late text")
            self.assertFalse(self.bar.transcript.toPlainText())
            self.assertEqual(self.controller.services.watch_window(111, cancel), "")
            reader.read.assert_called_once_with(111)

    def test_escape_twice(self):
        if os.name != "nt":
            self.skipTest("Windows keyboard")
        with patch("Frontend.Live.ctypes.windll.user32.GetAsyncKeyState", side_effect=[0x8000, 0, 0x8000]):
            self.bar._tick()
            self.assertTrue(self.bar.isVisible())
            self.bar._tick()
            self.bar._tick()
            self.assertFalse(self.bar.isVisible())
            self.assertFalse(self.controller.assistant.screen.active)
