#!/usr/bin/env python3
"""Listen for a wake word and react with matching eyes and a prerecorded bark."""

import argparse
import array
import math
import json
import os
from pathlib import Path
import select
from statistics import median

import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import wave

import numpy as np
from connector import create_reaction
from reaction_dispatch import dispatch_reaction, display_waiting

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280
DEVICE_SAMPLE_RATE = 48000
DEVICE_CHANNELS = 2
DEVICE_SAMPLE_BYTES = 4
DEVICE_FRAME_BYTES = FRAME_SAMPLES * 3 * DEVICE_CHANNELS * DEVICE_SAMPLE_BYTES


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        default=os.getenv("ALSA_DEVICE", "plughw:CARD=sndrpigooglevoi,DEV=0"),
        help="ALSA capture device (default: ALSA_DEVICE or Raspberry Pi I2S card)",
    )
    parser.add_argument(
        "--wake-word", default=os.getenv(
            "WAKE_WORD", "hey_jarvis"
        ),
        help="openWakeWord model name or ONNX path (default: hey_jarvis)",
    )
    parser.add_argument(
        "--threshold", type=float, default=float(os.getenv("WAKE_THRESHOLD", "0.5")),
        help="wake-word score threshold (default: 0.5)",
    )
    parser.add_argument(
        "--engine", choices=("local", "google", "gemini"),
        default=os.getenv("STT_ENGINE", "gemini").lower(),
        help="transcription engine: local Whisper, Google Cloud STT, or Gemini (default: gemini)",
    )
    parser.add_argument(
        "--model", default=os.getenv("WHISPER_MODEL", "tiny"),
        help="faster-whisper model size (default: tiny)",
    )
    parser.add_argument(
        "--gemini-model", default=os.getenv("GEMINI_MODEL", "gemini-3.5-transcribe"),
        help="Gemini transcription model (default: GEMINI_MODEL or gemini-3.5-transcribe)",
    )
    parser.add_argument(
        "--language", default=os.getenv("LANGUAGE", "hu"),
        help="language code (default: hu; Google services use hu-HU)",
    )
    parser.add_argument(
        "--silence-rms", type=int, default=int(os.getenv("SILENCE_RMS", "40")),
        help="RMS threshold for speech detection (default: 40)",
    )
    parser.add_argument(
        "--end-silence", type=float, default=float(os.getenv("END_SILENCE", "1.2")),
        help="silence seconds ending an utterance (default: 1.2)",
    )
    parser.add_argument(
        "--max-utterance", type=float, default=float(os.getenv("MAX_UTTERANCE", "8")),
        help="maximum utterance seconds (default: 8)",
    )
    parser.add_argument(
        "--command-timeout", type=float, default=float(os.getenv("COMMAND_TIMEOUT", "8")),
        help="seconds to wait for speech after wake word (default: 8)",
    )
    parser.add_argument(
        "--eye-url", default=os.getenv("EYE_CLIENT_URL", ""),
        help="eye service base URL; sends POST /wake when activated",
    )
    parser.add_argument(
        "--eye-timeout", type=float, default=float(os.getenv("EYE_TIMEOUT", "3")),
        help="seconds to wait for the eye service (default: 3)",
    )
    parser.add_argument("--once", action="store_true", help="exit after one wake/transcription")
    parser.add_argument(
        "--models-dir", type=Path, default=Path(os.getenv("MODELS_DIR", "/models/openwakeword")),
        help="directory for downloaded wake-word models (default: /models/openwakeword)",
    )
    return parser.parse_args()


def load_wake_detector(wake_word, models_dir):
    import openwakeword
    from openwakeword.model import Model

    model_name = wake_word.lower().replace(" ", "_")
    models_dir.mkdir(parents=True, exist_ok=True)

    requested_path = Path(wake_word).expanduser()
    if requested_path.suffix.lower() == ".onnx":
        wake_model_path = requested_path
    elif (models_dir / (model_name + ".onnx")).is_file():
        wake_model_path = models_dir / (model_name + ".onnx")
    elif model_name in openwakeword.MODELS:
        model_filename = Path(openwakeword.MODELS[model_name]["download_url"]).name
        model_stem = Path(model_filename).stem
        wake_model_path = models_dir / (model_stem + ".onnx")
    else:
        available = ", ".join(sorted(openwakeword.MODELS))
        raise SystemExit(
            "No custom ONNX model found for {!r} in {}. Put <wake_word>.onnx there, "
            "or use a pretrained name: {}"
            .format(wake_word, models_dir, available)
        )

    if not wake_model_path.is_file() and requested_path.suffix.lower() == ".onnx":
        raise SystemExit("Custom wake-word model file not found: {}".format(wake_model_path))

    openwakeword.utils.download_models(
        model_names=[wake_model_path.stem], target_directory=str(models_dir)
    )

    detector = Model(
        wakeword_models=[str(wake_model_path)],
        inference_framework="onnx",
        melspec_model_path=str(models_dir / "melspectrogram.onnx"),
        embedding_model_path=str(models_dir / "embedding_model.onnx"),
    )
    return detector, wake_model_path.stem


def start_capture(device):
    command = [
        "arecord", "--quiet", "-D", device, "-t", "raw",
        "-f", "S32_LE", "-r", str(DEVICE_SAMPLE_RATE), "-c", str(DEVICE_CHANNELS), "-",
    ]
    try:
        return subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0
        )
    except FileNotFoundError as exc:
        raise SystemExit(
            "arecord is missing; install it with: sudo apt install alsa-utils"
        ) from exc
    except OSError as exc:
        raise SystemExit("Could not start arecord: {}".format(exc)) from exc


def stop_capture(capture):
    capture.terminate()
    try:
        capture.wait(timeout=2)
    except subprocess.TimeoutExpired:
        capture.kill()
        capture.wait()
    finally:
        if capture.stdout:
            capture.stdout.close()
        if capture.stderr:
            capture.stderr.close()


def read_frame(capture):
    timeout = float(os.getenv("CAPTURE_READ_TIMEOUT", "5"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("CAPTURE_READ_TIMEOUT must be a positive finite number")
    deadline = time.monotonic() + timeout
    chunks = bytearray()
    while len(chunks) < DEVICE_FRAME_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([capture.stdout], [], [], remaining)[0]:
            raise TimeoutError(
                "Microphone audio stalled: no complete frame within {}s; check ALSA capture"
                .format(timeout)
            )
        chunk = capture.stdout.read(DEVICE_FRAME_BYTES - len(chunks))
        if not chunk:
            code = capture.poll()
            details = (
                capture.stderr.read().decode("utf-8", errors="replace").strip()
                if code is not None else ""
            )
            raise RuntimeError(
                "ALSA capture stopped{}{}; check the device name and capture support"
                .format(
                    " with exit code {}".format(code) if code is not None else "",
                    ": {}".format(details) if details else "",
                )
            )
        chunks.extend(chunk)

    device_samples = np.frombuffer(chunks, dtype="<i4").reshape(-1, DEVICE_CHANNELS)
    left_channel = device_samples[:, 0].astype(np.int64).reshape(-1, 3)
    samples_16k = (left_channel.sum(axis=1) // 3) >> 16
    return samples_16k.astype("<i2").tobytes()


def frame_rms(frame):
    samples = array.array("h")
    samples.frombytes(frame)
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


def capture_utterance(capture, silence_rms, end_silence, max_utterance, command_timeout):
    pre_roll = [read_frame(capture) for _ in range(3)]
    ambient_rms = median(frame_rms(frame) for frame in pre_roll)
    speech_threshold = max(silence_rms, int(ambient_rms * 1.8))
    print(
        "Speech RMS threshold: {} (ambient: {:.0f}); waiting up to {}s for speech"
        .format(speech_threshold, ambient_rms, command_timeout),
        flush=True,
    )

    frames = []
    speech_started = False
    silence_frames = 0
    end_silence_frames = max(1, math.ceil(end_silence * SAMPLE_RATE / FRAME_SAMPLES))
    max_frames = max(1, math.ceil(max_utterance * SAMPLE_RATE / FRAME_SAMPLES))
    timeout_frames = max(1, math.ceil(command_timeout * SAMPLE_RATE / FRAME_SAMPLES))

    for frame_index in range(max_frames + timeout_frames):
        frame = read_frame(capture)
        if frame_rms(frame) >= speech_threshold:
            if not speech_started:
                print("Speech detected; recording up to {}s.".format(max_utterance), flush=True)
                frames.extend(pre_roll)
            speech_started = True
            frames.append(frame)
            silence_frames = 0
        elif speech_started:
            frames.append(frame)
            silence_frames += 1
            if silence_frames >= end_silence_frames:
                break
        elif frame_index + 1 >= timeout_frames:
            break

        if speech_started and len(frames) >= max_frames:
            break

    return b"".join(frames) if speech_started else b""


def write_wav(audio_bytes, path):
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(audio_bytes)


def transcribe_local(path, model, language):
    segments, _ = model.transcribe(
        str(path), language=language, beam_size=1, vad_filter=True
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


def transcribe_google(path, language):
    try:
        from google.cloud import speech
    except ImportError as exc:
        raise SystemExit(
            "Google transcription support is missing; rebuild the container"
        ) from exc

    if "-" in language:
        google_language = language
    elif language.lower() == "hu":
        google_language = "hu-HU"
    else:
        google_language = language + "-US"

    api_key = os.getenv("GOOGLE_API_KEY")
    client_options = {"api_key": api_key} if api_key else None
    client = speech.SpeechClient(client_options=client_options)
    with open(path, "rb") as audio_file:
        audio = speech.RecognitionAudio(content=audio_file.read())
    config = speech.RecognitionConfig(
        encoding=speech.RecognitionConfig.AudioEncoding.LINEAR16,
        sample_rate_hertz=SAMPLE_RATE,
        language_code=google_language,
        audio_channel_count=1,
        enable_automatic_punctuation=True,
        model="latest_short",
    )
    response = client.recognize(
        config=config, audio=audio, timeout=float(os.getenv("STT_TIMEOUT", "60")), retry=None
    )
    return " ".join(result.alternatives[0].transcript for result in response.results).strip()


def transcribe_gemini(path, language, model_name):
    try:
        from google import genai
    except ImportError as exc:
        raise SystemExit(
            "Gemini transcription support is missing; rebuild the container"
        ) from exc

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("Set GEMINI_API_KEY to use Gemini transcription")

    language_code = "hu-HU" if language.lower() in ("hu", "hu-hu") else language
    client = genai.Client(
        api_key=api_key,
        http_options={
            "api_version": "v1beta",
            "timeout": int(float(os.getenv("STT_TIMEOUT", "60")) * 1000),
            "retry_options": {"attempts": 1},
        },
    )
    audio_file = None
    try:
        print("Gemini: uploading recorded audio...", flush=True)
        audio_file = client.files.upload(file=str(path))
        print("Gemini: upload complete; waiting for transcription...", flush=True)
        interaction = client.interactions.create(
            model=model_name,
            input=[{
                "type": "audio",
                "uri": audio_file.uri,
                "mime_type": audio_file.mime_type or "audio/wav",
            }],
            generation_config={
                "transcription_config": {
                    "language_codes": [language_code],
                    "mode": {"type": "verbatim"},
                }
            },
        )
        return (interaction.output_text or "").strip()
    finally:
        try:
            if audio_file is not None:
                client.files.delete(name=audio_file.name)
        except Exception as exc:
            print("Could not delete uploaded Gemini audio: {}".format(exc), flush=True)
        finally:
            client.close()


def notify_eye(eye_url, action, timeout):
    if not eye_url:
        return

    request = Request(
        eye_url.rstrip("/") + "/" + action,
        data=b"",
        headers={"Content-Type": "application/octet-stream"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            print("Eye display: {}".format(response.status), flush=True)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        print("Could not trigger eye animation: {}".format(exc), flush=True)


def main():
    args = parse_args()
    if args.threshold <= 0 or args.threshold > 1:
        raise SystemExit("--threshold must be greater than 0 and at most 1")
    if args.silence_rms < 0 or args.end_silence <= 0 or args.max_utterance <= 0:
        raise SystemExit("silence threshold must be non-negative and durations must be positive")
    if args.eye_timeout <= 0:
        raise SystemExit("--eye-timeout must be greater than zero")

    detector, wake_model_name = load_wake_detector(args.wake_word, args.models_dir)
    whisper_model = None
    if args.engine == "local":
        from faster_whisper import WhisperModel

        print("Loading local Whisper model {!r}...".format(args.model), flush=True)
        whisper_model = WhisperModel(args.model, device="cpu", compute_type="int8")

    capture = start_capture(args.device)
    animate_wake = os.getenv("EYE_WAKE_ANIMATION", "1").strip().lower() not in (
        "0", "false", "no", "off"
    )
    print(
        "Listening for {!r} on ALSA device {!r}. Press Ctrl+C to stop."
        .format(args.wake_word, args.device),
        flush=True,
    )
    try:
        while True:
            frame = read_frame(capture)
            samples = np.frombuffer(frame, dtype="<i2")
            score = detector.predict(samples).get(wake_model_name, 0.0)
            if score < args.threshold:
                continue

            print("Wake word detected; listening...", flush=True)
            wake_active = animate_wake
            waiting_fallback = False
            if animate_wake:
                notify_eye(args.eye_url, "wake", args.eye_timeout)
            try:
                recording_started = time.monotonic()
                audio_bytes = capture_utterance(
                    capture,
                    args.silence_rms,
                    args.end_silence,
                    args.max_utterance,
                    args.command_timeout,
                )
                print(
                    "Recording finished: {:.2f}s of audio, {:.2f}s elapsed."
                    .format(len(audio_bytes) / (SAMPLE_RATE * 2), time.monotonic() - recording_started),
                    flush=True,
                )
                if not audio_bytes:
                    print("No speech detected.", flush=True)
                    waiting_fallback = True
                else:
                    stop_capture(capture)
                    capture = None
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp:
                        temp_path = Path(temp.name)
                    try:
                        write_wav(audio_bytes, temp_path)
                        transcription_started = time.monotonic()
                        print("Transcribing with {}...".format(args.engine), flush=True)
                        if args.engine == "google":
                            transcript = transcribe_google(temp_path, args.language)
                        elif args.engine == "gemini":
                            transcript = transcribe_gemini(
                                temp_path, args.language, args.gemini_model
                            )
                        else:
                            transcript = transcribe_local(temp_path, whisper_model, args.language)
                        print(
                            "Transcription finished in {:.2f}s."
                            .format(time.monotonic() - transcription_started), flush=True,
                        )
                        transcript = transcript.strip()
                        print("Transcript: {}".format(transcript or "(no speech recognized)"), flush=True)
                        if transcript:
                            try:
                                reaction_started = time.monotonic()
                                print("Waiting for Ollama emotion...", flush=True)
                                reaction = create_reaction(transcript)
                                print(
                                    "Ollama finished in {:.2f}s."
                                    .format(time.monotonic() - reaction_started), flush=True,
                                )
                                print(
                                    "Dogi response: {}".format(
                                        json.dumps(reaction, ensure_ascii=False)
                                    ),
                                    flush=True,
                                )
                                if wake_active:
                                    notify_eye(args.eye_url, "idle", args.eye_timeout)
                                    wake_active = False
                                dispatch_reaction(reaction)
                            except (RuntimeError, ValueError) as exc:
                                print("Could not create Dogi response: {}".format(exc), flush=True)
                        else:
                            waiting_fallback = True
                    finally:
                        temp_path.unlink(missing_ok=True)
            except Exception as exc:
                print(
                    "Utterance failed ({}): {}. Returning to wake-word detection."
                    .format(type(exc).__name__, exc), flush=True,
                )
                waiting_fallback = True
                if capture is not None:
                    stop_capture(capture)
                    capture = None
            finally:
                if wake_active:
                    notify_eye(args.eye_url, "idle", args.eye_timeout)
                if waiting_fallback:
                    display_waiting()
                detector.reset()

            if args.once:
                break
            if capture is None:
                capture = start_capture(args.device)
                print("Resuming wake-word detection.", flush=True)
    except KeyboardInterrupt:
        print("Stopping listener.", flush=True)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        if capture is not None:
            stop_capture(capture)


if __name__ == "__main__":
    main()
