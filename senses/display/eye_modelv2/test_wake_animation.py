import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import app


class WakeAnimationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app.WAKE_ANIMATION_TASK = None
        app.WAKE_ANIMATION_STOP = asyncio.Event()
        app.WAKE_ANIMATION_LOCK = asyncio.Lock()

    async def asyncTearDown(self):
        if app.WAKE_ANIMATION_TASK is not None:
            app.WAKE_ANIMATION_STOP.set()
            await app.WAKE_ANIMATION_TASK
        app.WAKE_ANIMATION_TASK = None
        app.WAKE_ANIMATION_STOP = None

    async def test_idle_finishes_inflight_request_before_closing_client(self):
        started = asyncio.Event()
        finish = asyncio.Event()
        completed = asyncio.Event()
        response = MagicMock()

        async def post(*args, **kwargs):
            started.set()
            await finish.wait()
            completed.set()
            return response

        client = MagicMock()
        client.post = AsyncMock(side_effect=post)
        client.__aenter__.return_value = client
        with patch.object(app.httpx, "AsyncClient", return_value=client):
            app.WAKE_ANIMATION_TASK = asyncio.create_task(app.play_wake_animation(
                b"GIF89a", "http://display", app.WAKE_ANIMATION_STOP
            ))
            task = app.WAKE_ANIMATION_TASK
            stop = app.WAKE_ANIMATION_STOP
            await asyncio.wait_for(started.wait(), timeout=1)
            idle = asyncio.create_task(app.idle())
            await asyncio.wait_for(stop.wait(), timeout=1)
            self.assertFalse(task.done())
            self.assertFalse(completed.is_set())
            client.__aexit__.assert_not_called()
            finish.set()
            result = await asyncio.wait_for(idle, timeout=1)
        self.assertTrue(completed.is_set())
        self.assertFalse(task.cancelled())
        self.assertEqual(client.post.await_count, 1)
        response.raise_for_status.assert_called_once()
        self.assertEqual(result, {"status": "wake_animation_stopped"})
        self.assertIsNone(app.WAKE_ANIMATION_TASK)

    async def test_idle_leaves_local_gif_playback_untouched(self):
        displayed = asyncio.Event()
        stop = app.WAKE_ANIMATION_STOP
        response = MagicMock()

        async def post(*args, **kwargs):
            displayed.set()
            return response

        client = MagicMock()
        client.post = AsyncMock(side_effect=post)
        client.__aenter__.return_value = client
        with patch.object(app.httpx, "AsyncClient", return_value=client):
            app.WAKE_ANIMATION_TASK = asyncio.create_task(app.play_wake_animation(
                b"GIF89a", "http://display", stop
            ))
            await asyncio.wait_for(displayed.wait(), timeout=1)
            await asyncio.wait_for(app.idle(), timeout=1)
        self.assertEqual(client.post.await_count, 1)
        client.post.assert_awaited_once_with(
            "http://display/display", content=b"GIF89a",
            headers={"Content-Type": "image/gif"},
        )

    async def test_already_stopped_animation_does_not_replace_display(self):
        app.WAKE_ANIMATION_STOP.set()
        with patch.object(app.httpx, "AsyncClient") as client:
            await app.play_wake_animation(b"GIF89a", "http://display", app.WAKE_ANIMATION_STOP)
        client.assert_not_called()

    async def test_repeated_wake_uploads_gif_only_once(self):
        displayed = asyncio.Event()

        async def post(*args, **kwargs):
            displayed.set()
            return MagicMock()

        client = MagicMock()
        client.post = AsyncMock(side_effect=post)
        client.__aenter__.return_value = client
        with patch.object(app, "PI_DISPLAY_URL", "http://display"):
            with patch.object(app, "WAKE_GIF_PATH") as path:
                path.is_file.return_value = True
                path.read_bytes.return_value = b"GIF89a"
                with patch.object(app.httpx, "AsyncClient", return_value=client):
                    await app.wake()
                    await asyncio.wait_for(displayed.wait(), timeout=1)
                    await app.wake()
                    self.assertFalse(app.WAKE_ANIMATION_TASK.done())
                    await app.idle()
        path.read_bytes.assert_called_once()
        self.assertEqual(client.post.await_count, 1)

    async def test_idle_without_animation_is_safe(self):
        result = await app.idle()
        self.assertEqual(result, {"status": "wake_animation_stopped"})

    async def test_idle_cleans_up_failed_display_request(self):
        async def fail():
            raise app.httpx.HTTPError("display disconnected")

        app.WAKE_ANIMATION_TASK = asyncio.create_task(fail())
        result = await app.idle()
        self.assertEqual(result, {"status": "wake_animation_stopped"})
        self.assertIsNone(app.WAKE_ANIMATION_TASK)
        self.assertIsNone(app.WAKE_ANIMATION_STOP)


if __name__ == "__main__":
    unittest.main()