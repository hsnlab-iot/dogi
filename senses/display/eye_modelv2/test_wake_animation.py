import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import app


class WakeAnimationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app.WAKE_ANIMATION_ACTIVE = False
        app.WAKE_ANIMATION_LOCK = asyncio.Lock()
        self.response = MagicMock()
        self.client = MagicMock()
        self.client.post = AsyncMock(return_value=self.response)
        self.client.__aenter__.return_value = self.client
        client_patch = patch.object(app.httpx, "AsyncClient", return_value=self.client)
        client_patch.start()
        self.addCleanup(client_patch.stop)
        url_patch = patch.object(app, "PI_DISPLAY_URL", "http://display")
        url_patch.start()
        self.addCleanup(url_patch.stop)
        path_patch = patch.object(app, "WAKE_GIF_PATH")
        self.path = path_patch.start()
        self.addCleanup(path_patch.stop)
        self.path.is_file.return_value = True
        self.path.read_bytes.return_value = b"GIF89a"

    async def test_wake_uploads_complete_gif_before_returning(self):
        result = await app.wake()
        self.client.post.assert_awaited_once_with(
            "http://display/display", content=b"GIF89a",
            headers={"Content-Type": "image/gif"},
        )
        self.response.raise_for_status.assert_called_once()
        self.assertTrue(app.WAKE_ANIMATION_ACTIVE)
        self.assertEqual(result, {"status": "wake_animation_started"})

    async def test_repeated_wake_does_not_restart_animation(self):
        await app.wake()
        await app.wake()
        self.path.read_bytes.assert_called_once()
        self.assertEqual(self.client.post.await_count, 1)

    async def test_idle_waits_for_inflight_upload(self):
        started = asyncio.Event()
        finish = asyncio.Event()
        idle_started = asyncio.Event()

        async def post(*args, **kwargs):
            started.set()
            await finish.wait()
            return self.response

        async def stop():
            idle_started.set()
            return await app.idle()

        self.client.post.side_effect = post
        wake = asyncio.create_task(app.wake())
        await asyncio.wait_for(started.wait(), timeout=1)
        idle = asyncio.create_task(stop())
        try:
            await asyncio.wait_for(idle_started.wait(), timeout=1)
            self.assertFalse(wake.done())
            self.assertFalse(idle.done())
            self.client.__aexit__.assert_not_called()
        finally:
            finish.set()
            await asyncio.wait_for(asyncio.gather(wake, idle), timeout=1)
        self.assertFalse(wake.cancelled())
        self.assertFalse(app.WAKE_ANIMATION_ACTIVE)

    async def test_idle_preserves_local_playback_and_allows_next_wake(self):
        await app.wake()
        result = await app.idle()
        self.assertEqual(result, {"status": "wake_animation_stopped"})
        self.assertFalse(app.WAKE_ANIMATION_ACTIVE)
        self.assertEqual(self.client.post.await_count, 1)
        await app.wake()
        self.assertEqual(self.client.post.await_count, 2)

    async def test_idle_without_wake_is_safe(self):
        await app.idle()
        self.assertFalse(app.WAKE_ANIMATION_ACTIVE)
        self.client.post.assert_not_called()

    async def test_failed_upload_does_not_mark_animation_active(self):
        self.client.post.side_effect = app.httpx.HTTPError("display disconnected")
        with self.assertRaises(app.HTTPException) as error:
            await app.wake()
        self.assertEqual(error.exception.status_code, 502)
        self.assertFalse(app.WAKE_ANIMATION_ACTIVE)
        await app.idle()

    async def test_empty_animation_is_rejected_without_upload(self):
        self.path.read_bytes.return_value = b""
        with self.assertRaises(app.HTTPException) as error:
            await app.wake()
        self.assertEqual(error.exception.status_code, 503)
        self.client.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()