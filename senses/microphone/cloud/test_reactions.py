import array
import importlib.util
import json
import os
import sys
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.request import OpenerDirector

import connector
import reaction_dispatch


ASSETS = Path(__file__).resolve().parents[2] / "assets"
VOICE_CLIENT_PATH = ASSETS.parent / "speaker" / "text-to-bark" / "voice_client.py"
VOICE_CLIENT_SPEC = importlib.util.spec_from_file_location("voice_client", VOICE_CLIENT_PATH)
voice_client = importlib.util.module_from_spec(VOICE_CLIENT_SPEC)
VOICE_CLIENT_SPEC.loader.exec_module(voice_client)
LISTEN_SPEC = importlib.util.spec_from_file_location("listen", Path(__file__).with_name("listen.py"))
listen = importlib.util.module_from_spec(LISTEN_SPEC)
with patch.dict(sys.modules, {"numpy": MagicMock()}):
    LISTEN_SPEC.loader.exec_module(listen)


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
        with patch.object(OpenerDirector, "open", return_value=self.response({"emotion": "happy"})) as request:
            self.assertEqual(connector.create_reaction("Good dog!"), {"emotion": "happy"})
        payload = json.loads(request.call_args.args[0].data)
        self.assertIs(payload["think"], False)
        self.assertEqual(payload["options"]["num_predict"], 64)
        self.assertEqual(payload["options"]["temperature"], 0)
        schema = payload["format"]
        self.assertEqual(schema["required"], ["emotion"])
        self.assertEqual(set(schema["properties"]), {"emotion"})
        eyes = json.loads((ASSETS / "eyes" / "eye_expressions.json").read_text(encoding="utf-8"))["eyes"]
        sounds = json.loads((ASSETS / "barks" / "barks.json").read_text(encoding="utf-8"))["sounds"]
        self.assertEqual(set(schema["properties"]["emotion"]["enum"]), set(eyes) & set(sounds))
        for emotion in schema["properties"]["emotion"]["enum"]:
            self.assertTrue((ASSETS / "eyes" / eyes[emotion]["animation"]).is_file())
            self.assertTrue((ASSETS / "barks" / sounds[emotion]["file"]).is_file())

    def test_sleepy_cue_has_explicit_matching_example(self):
        transcript = "\u00e1lmos vagy"
        with patch.object(OpenerDirector, "open", return_value=self.response({"emotion": "sleepy"})) as request:
            self.assertEqual(connector.create_reaction(transcript), {"emotion": "sleepy"})
        messages = json.loads(request.call_args.args[0].data)["messages"]
        self.assertEqual(messages[-1], {"role": "user", "content": transcript})
        example_index = messages.index({"role": "user", "content": transcript})
        self.assertEqual(json.loads(messages[example_index + 1]["content"]), {"emotion": "sleepy"})
        self.assertIn("Respect negation", messages[0]["content"])
        self.assertIn("not as a generic friendly default", messages[0]["content"])

    def test_context_examples_cover_emotions_without_direct_requests(self):
        transcript = "Tell me how you would react to this situation."
        with patch.object(OpenerDirector, "open", return_value=self.response({"emotion": "happy"})) as request:
            connector.create_reaction(transcript)
        payload = json.loads(request.call_args.args[0].data)
        messages = payload["messages"]
        examples = {
            user["content"]: json.loads(assistant["content"])["emotion"]
            for user, assistant in zip(messages[1:-1:2], messages[2:-1:2])
        }
        self.assertEqual(examples["Elfogyott a jutifalat, \u00e9s a bolt is bez\u00e1rt."], "sad")
        self.assertEqual(examples["A post\u00e1s ma neked hozott fizet\u00e9st!"], "surprised")
        self.assertEqual(examples["Ha el\u00e1sol egy kekszet, kin\u0151 bel\u0151le egy kekszfa?"], "thinking")
        self.assertEqual(set(examples.values()), set(payload["format"]["properties"]["emotion"]["enum"]))
        self.assertIn("even when no emotion word is spoken", messages[0]["content"])
        self.assertIn("interpret the whole transcript", messages[0]["content"])
        self.assertEqual(messages[-1], {"role": "user", "content": transcript})

    def test_ollama_timeout_is_configurable_and_identified(self):
        with patch.dict(os.environ, {"OLLAMA_TIMEOUT": "123"}):
            with patch.object(OpenerDirector, "open", side_effect=TimeoutError()) as request:
                with self.assertRaisesRegex(RuntimeError, "timed out after 123.0s"):
                    connector.create_reaction("Good dog!")
        self.assertEqual(request.call_args.kwargs["timeout"], 123)

    def test_rejects_unknown_emotion_and_extra_fields(self):
        for reaction in ({"emotion": "unknown"}, {"emotion": []},
                         {"emotion": "happy", "speech": "Hello"}, {}):
            with self.subTest(reaction=reaction):
                with patch.object(OpenerDirector, "open", return_value=self.response(reaction)):
                    with self.assertRaises(RuntimeError):
                        connector.create_reaction("Good dog!")

    def test_empty_transcript_does_not_call_ollama(self):
        with patch.object(OpenerDirector, "open") as request:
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
            with patch.object(OpenerDirector, "open", return_value=self.response({"emotion": "happy"})) as request:
                connector.create_reaction("Good dog!")
        payload = json.loads(request.call_args.args[0].data)
        schema = payload["format"]
        self.assertEqual(schema["properties"]["emotion"]["enum"], ["happy"])
        for message in payload["messages"]:
            if message["role"] == "assistant":
                self.assertEqual(json.loads(message["content"]), {"emotion": "happy"})

    def test_no_shared_emotions_does_not_call_ollama(self):
        eyes = {"eyes": {"happy": {"animation": "happy.gif"}}}
        sounds = {"sounds": {"sad": {"file": "sad.wav"}}}
        with patch.object(Path, "read_text", side_effect=[json.dumps(eyes), json.dumps(sounds)]):
            with patch.object(OpenerDirector, "open") as request:
                with self.assertRaisesRegex(RuntimeError, "no matching"):
                    connector.create_reaction("Good dog!")
                request.assert_not_called()

    def test_ollama_bypasses_proxy_environment(self):
        requests = []

        class OllamaHandler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(self.path)
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({
                    "message": {"content": json.dumps({"emotion": "happy"})}
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            proxy = "http://127.0.0.1:1"
            with patch.dict(os.environ, {
                "http_proxy": proxy, "HTTP_PROXY": proxy,
                "https_proxy": proxy, "HTTPS_PROXY": proxy,
                "all_proxy": proxy, "ALL_PROXY": proxy,
                "no_proxy": "", "NO_PROXY": "",
                "OLLAMA_URL": "http://127.0.0.1:{}".format(server.server_port),
                "OLLAMA_TIMEOUT": "2",
            }):
                self.assertEqual(connector.create_reaction("Good dog!"), {"emotion": "happy"})
                self.assertEqual(os.environ["http_proxy"], proxy)
                self.assertEqual(os.environ["no_proxy"], "")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertEqual(requests, ["/api/chat"])

    def test_dispatch_uses_same_emotion_for_eyes_and_bark(self):
        with patch.object(reaction_dispatch, "display_expression") as display:
            with patch.object(reaction_dispatch.subprocess, "run") as playback:
                reaction_dispatch.dispatch_reaction({"emotion": "happy"})
        self.assertEqual(display.call_args.args[0], "happy")
        command = playback.call_args.args[0]
        self.assertEqual(command[-2], "--wav")
        self.assertEqual(Path(command[-1]), ASSETS / "barks" / "wav" / "bark_happy.wav")

    def test_static_waiting_uses_png_without_playing_bark(self):
        response = MagicMock()
        response.__enter__.return_value.status = 200
        with patch.object(reaction_dispatch, "urlopen", return_value=response) as request:
            with patch.object(reaction_dispatch, "play_bark") as bark:
                reaction_dispatch.display_waiting()
        sent = request.call_args.args[0]
        self.assertEqual(sent.get_header("Content-type"), "image/png")
        self.assertEqual(sent.data, (ASSETS / "eyes" / "png" / "eye_waiting.png").read_bytes())
        bark.assert_not_called()

    def test_static_waiting_failure_is_nonfatal(self):
        with patch.object(reaction_dispatch, "display_expression", side_effect=RuntimeError("offline")):
            reaction_dispatch.display_waiting()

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


class ListenerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.detector = MagicMock()
        self.detector.predict.return_value = {"hey_jarvis": 1.0}
        self.capture = MagicMock()
        self.recording = MagicMock(side_effect=lambda *args: self.events.append("capture") or b"audio")
        self.ollama = MagicMock(side_effect=lambda *args: self.during_processing("ollama", {"emotion": "happy"}))
        arguments = patch("sys.argv", ["listen.py", "--once", "--engine", "gemini"])
        arguments.start()
        self.addCleanup(arguments.stop)
        environment = patch.dict(os.environ, {"EYE_WAKE_ANIMATION": "1"})
        environment.start()
        self.addCleanup(environment.stop)
        functions = patch.multiple(
            listen,
            load_wake_detector=MagicMock(return_value=(self.detector, "hey_jarvis")),
            start_capture=MagicMock(return_value=self.capture),
            read_frame=MagicMock(return_value=b"\0\0" * 1280),
            notify_eye=MagicMock(side_effect=lambda url, action, timeout: self.events.append(action)),
            capture_utterance=self.recording,
            write_wav=MagicMock(),
            transcribe_gemini=MagicMock(side_effect=lambda *args: self.during_processing("transcribe", "Good dog!")),
            create_reaction=self.ollama,
            dispatch_reaction=MagicMock(side_effect=lambda *args: self.during_processing("dispatch", None)),
            display_waiting=MagicMock(side_effect=lambda: self.events.append("static_waiting")),
        )
        functions.start()
        self.addCleanup(functions.stop)

    def during_processing(self, event, result):
        self.capture.terminate.assert_called_once()
        self.capture.wait.assert_called_once()
        self.capture.stdout.close.assert_called_once()
        self.capture.stderr.close.assert_called_once()
        self.events.append(event)
        return result

    def test_animation_runs_until_emotion_is_ready(self):
        listen.main()
        self.assertEqual(self.events, ["wake", "capture", "transcribe", "ollama", "idle", "dispatch"])
        self.detector.reset.assert_called_once()
        self.capture.terminate.assert_called_once()

    def test_animation_can_be_disabled_without_disabling_reaction(self):
        with patch.dict(os.environ, {"EYE_WAKE_ANIMATION": "0"}):
            listen.main()
        self.assertEqual(self.events, ["capture", "transcribe", "ollama", "dispatch"])

    def test_stage_logs_identify_where_processing_waits(self):
        with patch("builtins.print") as output:
            listen.main()
        messages = [str(call.args[0]) for call in output.call_args_list]
        stages = [
            "Recording finished:", "Transcribing with gemini...",
            "Transcription finished in", "Waiting for Ollama emotion...",
            "Ollama finished in",
        ]
        positions = [next(index for index, message in enumerate(messages) if message.startswith(stage)) for stage in stages]
        self.assertEqual(positions, sorted(positions))

    def test_capture_failure_still_stops_animation(self):
        self.recording.side_effect = RuntimeError("capture failed")
        listen.main()
        self.assertEqual(self.events, ["wake", "idle", "static_waiting"])
        self.detector.reset.assert_called_once()
        self.capture.terminate.assert_called_once()

    def test_ollama_timeout_stops_animation_during_cleanup(self):
        self.ollama.side_effect = RuntimeError("Ollama timed out")
        listen.main()
        self.assertEqual(self.events, ["wake", "capture", "transcribe", "idle"])
        self.detector.reset.assert_called_once()

    def test_no_speech_replaces_animation_with_static_waiting(self):
        self.recording.side_effect = lambda *args: self.events.append("capture") or b""
        listen.main()
        self.assertEqual(self.events, ["wake", "capture", "idle", "static_waiting"])
        self.ollama.assert_not_called()
        listen.dispatch_reaction.assert_not_called()

    def test_empty_transcript_shows_static_waiting_without_bark(self):
        listen.transcribe_gemini.side_effect = lambda *args: self.during_processing("transcribe", "   ")
        listen.main()
        self.assertEqual(self.events, ["wake", "capture", "transcribe", "idle", "static_waiting"])
        self.ollama.assert_not_called()
        listen.dispatch_reaction.assert_not_called()

    def test_no_speech_shows_static_waiting_with_wake_animation_disabled(self):
        self.recording.side_effect = lambda *args: self.events.append("capture") or b""
        with patch.dict(os.environ, {"EYE_WAKE_ANIMATION": "0"}):
            listen.main()
        self.assertEqual(self.events, ["capture", "static_waiting"])

    def test_capture_restarts_after_playback(self):
        arguments = listen.parse_args()
        arguments.once = False
        next_capture = MagicMock()
        listen.start_capture.side_effect = [self.capture, next_capture]
        listen.read_frame.side_effect = [b"\0\0" * 1280, KeyboardInterrupt()]
        with patch.object(listen, "parse_args", return_value=arguments):
            listen.main()
        self.assertEqual(listen.start_capture.call_count, 2)
        self.assertEqual(self.events[-1], "dispatch")
        self.capture.terminate.assert_called_once()
        next_capture.terminate.assert_called_once()

    def test_capture_is_closed_after_transcription_failure(self):
        listen.transcribe_gemini.side_effect = RuntimeError("transcription failed")
        listen.main()
        self.capture.terminate.assert_called_once()
        self.capture.stdout.close.assert_called_once()
        self.capture.stderr.close.assert_called_once()
        listen.start_capture.assert_called_once()

    def test_transcription_timeout_returns_to_wake_listening(self):
        arguments = listen.parse_args()
        arguments.once = False
        next_capture = MagicMock()
        listen.start_capture.side_effect = [self.capture, next_capture]
        listen.read_frame.side_effect = [b"\0\0" * 1280, KeyboardInterrupt()]
        listen.transcribe_gemini.side_effect = TimeoutError("STT timeout")
        with patch.object(listen, "parse_args", return_value=arguments):
            listen.main()
        self.assertEqual(listen.start_capture.call_count, 2)
        self.assertEqual(self.events, ["wake", "capture", "idle", "static_waiting"])
        self.ollama.assert_not_called()
        next_capture.terminate.assert_called_once()

    def test_stalled_recording_reopens_capture(self):
        arguments = listen.parse_args()
        arguments.once = False
        next_capture = MagicMock()
        listen.start_capture.side_effect = [self.capture, next_capture]
        listen.read_frame.side_effect = [b"\0\0" * 1280, KeyboardInterrupt()]
        self.recording.side_effect = TimeoutError("Microphone audio stalled")
        with patch.object(listen, "parse_args", return_value=arguments):
            listen.main()
        self.capture.terminate.assert_called_once()
        self.assertEqual(listen.start_capture.call_count, 2)
        self.assertEqual(self.events, ["wake", "idle", "static_waiting"])

    def test_unresponsive_capture_is_killed_and_pipes_closed(self):
        self.capture.wait.side_effect = [listen.subprocess.TimeoutExpired("arecord", 2), None]
        listen.stop_capture(self.capture)
        self.capture.kill.assert_called_once()
        self.assertEqual(self.capture.wait.call_count, 2)
        self.capture.stdout.close.assert_called_once()
        self.capture.stderr.close.assert_called_once()


class MicrophoneReadTests(unittest.TestCase):
    def test_silent_pipe_times_out_without_blocking_read(self):
        capture = MagicMock()
        with patch.dict(os.environ, {"CAPTURE_READ_TIMEOUT": "2"}):
            with patch.object(listen.select, "select", return_value=([], [], [])):
                with self.assertRaisesRegex(TimeoutError, "Microphone audio stalled"):
                    listen.read_frame(capture)
        capture.stdout.read.assert_not_called()
        capture.stderr.read.assert_not_called()

    def test_partial_frame_cannot_wait_forever(self):
        capture = MagicMock()
        capture.stdout.read.return_value = b"\0" * 8
        ready = ([capture.stdout], [], [])
        with patch.object(listen.select, "select", side_effect=[ready, ([], [], [])]):
            with self.assertRaisesRegex(TimeoutError, "Microphone audio stalled"):
                listen.read_frame(capture)
        capture.stdout.read.assert_called_once()

    def test_eof_does_not_block_reading_stderr_of_running_process(self):
        capture = MagicMock()
        capture.stdout.read.return_value = b""
        capture.poll.return_value = None
        with patch.object(listen.select, "select", return_value=([capture.stdout], [], [])):
            with self.assertRaisesRegex(RuntimeError, "ALSA capture stopped"):
                listen.read_frame(capture)
        capture.stderr.read.assert_not_called()


class SpeechSensitivityTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {}, clear=True), patch("sys.argv", ["listen.py"]):
            self.arguments = listen.parse_args()
        self.quiet = self.frame(4)
        self.speech = self.frame(50)

    def frame(self, amplitude):
        return array.array("h", [amplitude] * listen.FRAME_SAMPLES).tobytes()

    def record(self, frames):
        with patch.object(listen, "read_frame", side_effect=frames):
            return listen.capture_utterance(
                MagicMock(), self.arguments.silence_rms,
                self.arguments.end_silence, self.arguments.max_utterance,
                self.arguments.command_timeout,
            )

    def test_quieter_speech_is_detected(self):
        self.assertEqual(self.arguments.silence_rms, 40)
        audio = self.record([self.quiet] * 3 + [self.speech] * 3 + [self.quiet] * 15)
        self.assertIn(self.speech * 3, audio)

    def test_speech_can_start_five_seconds_after_wake(self):
        self.assertEqual(self.arguments.command_timeout, 8)
        audio = self.record([self.quiet] * (3 + 63) + [self.speech] * 3 + [self.quiet] * 15)
        self.assertIn(self.speech * 3, audio)

    def test_one_second_pause_does_not_cut_off_speech(self):
        self.assertEqual(self.arguments.end_silence, 1.2)
        audio = self.record(
            [self.quiet] * 3 + [self.speech] * 2 + [self.quiet] * 13
            + [self.speech] * 2 + [self.quiet] * 15
        )
        self.assertIn(self.speech * 2 + self.quiet * 13 + self.speech * 2, audio)

    def test_background_noise_does_not_trigger_speech(self):
        self.assertEqual(self.record([self.quiet] * (3 + 100)), b"")

    def test_sensitivity_can_be_overridden(self):
        with patch.dict(os.environ, {
            "SILENCE_RMS": "60", "END_SILENCE": "1.6", "COMMAND_TIMEOUT": "10",
        }), patch("sys.argv", ["listen.py"]):
            arguments = listen.parse_args()
        self.assertEqual(arguments.silence_rms, 60)
        self.assertEqual(arguments.end_silence, 1.6)
        self.assertEqual(arguments.command_timeout, 10)


class GeminiTranscriptionTests(unittest.TestCase):
    def setUp(self):
        self.genai = types.ModuleType("google.genai")
        self.genai.Client = MagicMock()
        self.client = self.genai.Client.return_value
        self.audio = types.SimpleNamespace(
            name="files/test-audio",
            uri="https://generativelanguage.googleapis.com/v1beta/files/test-audio",
            mime_type="audio/wav",
        )
        self.client.files.upload.return_value = self.audio
        self.client.interactions.create.return_value.output_text = " Good dog! "
        google = types.ModuleType("google")
        google.genai = self.genai
        modules = patch.dict(sys.modules, {"google": google, "google.genai": self.genai})
        modules.start()
        self.addCleanup(modules.stop)
        environment = patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
        environment.start()
        self.addCleanup(environment.stop)

    def test_sends_typed_audio_input_and_deletes_upload(self):
        self.assertEqual(listen.transcribe_gemini("speech.wav", "hu", "gemini-3.5-transcribe"), "Good dog!")
        self.client.interactions.create.assert_called_once_with(
            model="gemini-3.5-transcribe",
            input=[{"type": "audio", "uri": self.audio.uri, "mime_type": "audio/wav"}],
            generation_config={"transcription_config": {
                "language_codes": ["hu-HU"], "mode": {"type": "verbatim"},
            }},
        )
        self.client.files.delete.assert_called_once_with(name=self.audio.name)
        self.client.close.assert_called_once()

    def test_transcription_requests_use_timeout_without_automatic_retries(self):
        with patch.dict(os.environ, {"STT_TIMEOUT": "25"}):
            listen.transcribe_gemini("speech.wav", "hu", "gemini-3.5-transcribe")
        options = self.genai.Client.call_args.kwargs["http_options"]
        self.assertEqual(options["timeout"], 25000)
        self.assertEqual(options["retry_options"], {"attempts": 1})

    def test_failed_request_still_deletes_upload_and_closes(self):
        self.client.interactions.create.side_effect = RuntimeError("rejected")
        with self.assertRaisesRegex(RuntimeError, "rejected"):
            listen.transcribe_gemini("speech.wav", "hu", "gemini-3.5-transcribe")
        self.client.files.delete.assert_called_once_with(name=self.audio.name)
        self.client.close.assert_called_once()

    def test_failed_upload_closes_without_deleting(self):
        self.client.files.upload.side_effect = RuntimeError("upload failed")
        with self.assertRaisesRegex(RuntimeError, "upload failed"):
            listen.transcribe_gemini("speech.wav", "hu", "gemini-3.5-transcribe")
        self.client.interactions.create.assert_not_called()
        self.client.files.delete.assert_not_called()
        self.client.close.assert_called_once()

    def test_missing_mime_type_defaults_to_wav(self):
        self.audio.mime_type = None
        listen.transcribe_gemini("speech.wav", "en-GB", "gemini-3.5-transcribe")
        arguments = self.client.interactions.create.call_args.kwargs
        self.assertEqual(arguments["input"][0]["mime_type"], "audio/wav")
        self.assertEqual(arguments["generation_config"]["transcription_config"]["language_codes"], ["en-GB"])


if __name__ == "__main__":
    unittest.main()