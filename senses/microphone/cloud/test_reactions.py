import importlib.util
import json
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import connector
import reaction_dispatch


ASSETS = Path(__file__).resolve().parents[2] / "assets"
VOICE_CLIENT_PATH = ASSETS.parent / "speaker" / "text-to-bark" / "voice_client.py"
VOICE_CLIENT_SPEC = importlib.util.spec_from_file_location("voice_client", VOICE_CLIENT_PATH)
voice_client = importlib.util.module_from_spec(VOICE_CLIENT_SPEC)
VOICE_CLIENT_SPEC.loader.exec_module(voice_client)


class ReactionTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "EYE_EXPRESSIONS_PATH": str(ASSETS / "eyes" / "eye_expressions.json"),
            "BARKS_PATH": str(ASSETS / "barks" / "barks.json"),
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def response(self, reaction):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "message": {"content": json.dumps(reaction)}
        }).encode("utf-8")
        return response

    def test_selects_one_shared_emotion(self):
        with patch.object(connector, "urlopen", return_value=self.response({"emotion": "happy"})) as request:
            self.assertEqual(connector.create_reaction("Good dog!"), {"emotion": "happy"})
        payload = json.loads(request.call_args.args[0].data)
        schema = payload["format"]
        self.assertEqual(schema["required"], ["emotion"])
        self.assertEqual(set(schema["properties"]), {"emotion"})
        eyes = json.loads((ASSETS / "eyes" / "eye_expressions.json").read_text(encoding="utf-8"))["eyes"]
        sounds = json.loads((ASSETS / "barks" / "barks.json").read_text(encoding="utf-8"))["sounds"]
        self.assertEqual(set(schema["properties"]["emotion"]["enum"]), set(eyes) & set(sounds))
        for emotion in schema["properties"]["emotion"]["enum"]:
            self.assertTrue((ASSETS / "eyes" / eyes[emotion]["animation"]).is_file())
            self.assertTrue((ASSETS / "barks" / sounds[emotion]["file"]).is_file())

    def test_rejects_unknown_emotion_and_extra_fields(self):
        for reaction in ({"emotion": "unknown"}, {"emotion": []},
                         {"emotion": "happy", "speech": "Hello"}, {}):
            with self.subTest(reaction=reaction):
                with patch.object(connector, "urlopen", return_value=self.response(reaction)):
                    with self.assertRaises(RuntimeError):
                        connector.create_reaction("Good dog!")

    def test_empty_transcript_does_not_call_ollama(self):
        with patch.object(connector, "urlopen") as request:
            with self.assertRaises(ValueError):
                connector.create_reaction(" ")
            request.assert_not_called()

    def test_only_shared_emotions_are_offered(self):
        eyes = {"eyes": {
            "happy": {"animation": "happy.gif"},
            "sad": {"animation": "sad.gif"},
        }}
        sounds = {"sounds": {"happy": {"file": "happy.wav"}}}
        with patch.object(Path, "read_text", side_effect=[json.dumps(eyes), json.dumps(sounds)]):
            with patch.object(connector, "urlopen", return_value=self.response({"emotion": "happy"})) as request:
                connector.create_reaction("Good dog!")
        schema = json.loads(request.call_args.args[0].data)["format"]
        self.assertEqual(schema["properties"]["emotion"]["enum"], ["happy"])

    def test_no_shared_emotions_does_not_call_ollama(self):
        eyes = {"eyes": {"happy": {"animation": "happy.gif"}}}
        sounds = {"sounds": {"sad": {"file": "sad.wav"}}}
        with patch.object(Path, "read_text", side_effect=[json.dumps(eyes), json.dumps(sounds)]):
            with patch.object(connector, "urlopen") as request:
                with self.assertRaisesRegex(RuntimeError, "no matching"):
                    connector.create_reaction("Good dog!")
                request.assert_not_called()

    def test_dispatch_uses_same_emotion_for_eyes_and_bark(self):
        with patch.object(reaction_dispatch, "display_expression") as display:
            with patch.object(reaction_dispatch.subprocess, "run") as playback:
                reaction_dispatch.dispatch_reaction({"emotion": "happy"})
        self.assertEqual(display.call_args.args[0], "happy")
        command = playback.call_args.args[0]
        self.assertEqual(command[-2], "--wav")
        self.assertEqual(Path(command[-1]), ASSETS / "barks" / "wav" / "bark_happy.wav")

    def test_display_failure_does_not_suppress_bark(self):
        with patch.object(reaction_dispatch, "display_expression", side_effect=RuntimeError("offline")):
            with patch.object(reaction_dispatch, "play_bark") as playback:
                reaction_dispatch.dispatch_reaction({"emotion": "sad"})
        playback.assert_called_once_with("sad")

    def test_rejects_bark_path_outside_assets(self):
        manifest = {"sounds": {"happy": {"file": "../outside.wav"}}}
        with patch.object(Path, "read_text", return_value=json.dumps(manifest)):
            with patch.object(reaction_dispatch.subprocess, "run") as playback:
                with self.assertRaisesRegex(RuntimeError, "escapes"):
                    reaction_dispatch.play_bark("happy")
                playback.assert_not_called()

    def test_local_wav_does_not_request_tts(self):
        with patch("sys.argv", ["voice_client.py", "--wav", "happy.wav"]):
            with patch.object(voice_client, "play_wav") as playback:
                with patch.object(voice_client, "request_speech") as tts:
                    voice_client.main()
        playback.assert_called_once_with("happy.wav")
        tts.assert_not_called()

    def test_playback_scales_volume_and_preserves_original(self):
        bark_path = str(ASSETS / "barks" / "wav" / "bark_happy.wav")
        with patch.object(voice_client, "VOLUME", 0.1):
            with patch.object(voice_client.subprocess, "run") as playback:
                voice_client.play_wav(bark_path)
        scaled_path = Path(playback.call_args.args[0][-1])
        self.assertNotEqual(scaled_path, Path(bark_path))
        self.assertFalse(scaled_path.exists())
        self.assertTrue(Path(bark_path).is_file())

    def test_text_to_speech_still_plays_and_cleans_up(self):
        with patch.object(voice_client, "request_speech", return_value=b"test audio") as tts:
            with patch.object(voice_client, "play_wav") as playback:
                voice_client.speak_text("Hello")
        tts.assert_called_once_with("Hello")
        playback.assert_called_once()
        self.assertFalse(Path(playback.call_args.args[0]).exists())


if __name__ == "__main__":
    unittest.main()