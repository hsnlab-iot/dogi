import importlib.util
import io
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


SPEC = importlib.util.spec_from_file_location("eye_display", Path(__file__).with_name("main.py"))
display = importlib.util.module_from_spec(SPEC)
with patch.dict(sys.modules, {name: MagicMock() for name in ("numpy", "spidev", "gpiozero", "PIL")}):
    SPEC.loader.exec_module(display)


class AnimationPlayerTests(unittest.TestCase):
    def setUp(self):
        self.device = MagicMock()
        self.player = display.AnimationPlayer(self.device)
        self.addCleanup(self.player.close)

    def test_animation_repeats_until_replaced(self):
        repeated = threading.Event()
        frames = []

        def draw(frame):
            frames.append(frame)
            if len(frames) >= 3:
                repeated.set()

        self.device.display.side_effect = draw
        self.player.replace([("first", 0.01), ("second", 0.01)])
        self.assertTrue(repeated.wait(timeout=1))
        self.assertEqual(frames[:3], ["first", "second", "first"])

    def test_new_wake_frame_interrupts_emotion_without_waiting(self):
        emotion = threading.Event()
        wake = threading.Event()
        frames = []

        def draw(frame):
            frames.append(frame)
            (wake if frame == "wake" else emotion).set()

        self.device.display.side_effect = draw
        self.player.replace([("emotion", 60), ("old-second-frame", 60)])
        self.assertTrue(emotion.wait(timeout=1))
        self.player.replace([("wake", 0.01)])
        self.assertTrue(wake.wait(timeout=1))
        self.assertEqual(frames, ["emotion", "wake"])

    def test_static_frame_is_not_redrawn(self):
        drawn = threading.Event()
        self.device.display.side_effect = lambda frame: drawn.set()
        self.player.replace([("static", 0.01)])
        self.assertTrue(drawn.wait(timeout=1))
        self.player.close()
        self.device.display.assert_called_once_with("static")

    def test_close_interrupts_long_frame_delay(self):
        drawn = threading.Event()
        self.device.display.side_effect = lambda frame: drawn.set()
        self.player.replace([("first", 60), ("second", 60)])
        self.assertTrue(drawn.wait(timeout=1))
        closed = threading.Event()
        thread = threading.Thread(target=lambda: (self.player.close(), closed.set()), daemon=True)
        thread.start()
        self.assertTrue(closed.wait(timeout=1))
        thread.join(timeout=1)
        self.assertFalse(self.player.thread.is_alive())


class DisplayHandlerTests(unittest.TestCase):
    def test_post_schedules_all_frames_without_blocking_on_playback(self):
        handler = object.__new__(display.DisplayHandler)
        handler.path = "/display"
        handler.headers = {"Content-Length": "3"}
        handler.rfile = io.BytesIO(b"gif")
        handler.send_json = MagicMock()
        handler.send_error = MagicMock()
        image = MagicMock()
        image.n_frames = 2
        image.info = {"duration": 50}
        opened = MagicMock()
        opened.__enter__.return_value = image
        player = MagicMock()
        with patch.object(display.Image, "open", return_value=opened):
            with patch.object(display, "circular_frame", side_effect=["first", "second"]):
                with patch.object(display, "player", player):
                    handler.do_POST()
        player.replace.assert_called_once_with([("first", 0.05), ("second", 0.05)])
        handler.send_error.assert_not_called()
        handler.send_json.assert_called_once_with(b'{"status":"displayed"}')

    def test_client_disconnect_does_not_stop_animation(self):
        handler = object.__new__(display.DisplayHandler)
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.wfile = MagicMock()
        handler.wfile.write.side_effect = BrokenPipeError()
        handler.send_json(b'{"status":"displayed"}')
        self.assertTrue(handler.close_connection)


if __name__ == "__main__":
    unittest.main()