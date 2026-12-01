# Microphone

The microphone service owns the listen-to-reaction path: ALSA capture, local wake-word detection, speech transcription, Ollama response generation, and dispatch to the eye display and speaker.

## Runtime Flow

1. `listen.py` reads 16 kHz mono frames from the configured ALSA capture device.
2. `openwakeword` evaluates the model selected by `WAKE_WORD`. Compose defaults to `hey_jarvis`; a custom ONNX path is also supported. The default score threshold is `0.5`.
3. After wake, the service calls `POST /wake` on the eye-model API and records one utterance. The wake GIF is uploaded once and loops locally using the same display worker as the emotion GIFs. Recording ends after `1.2` seconds of silence, at an 8-second maximum; it waits up to 8 seconds for speech to start. The default speech RMS floor is `40`, with an adaptive background-noise threshold. The wake animation continues during transcription and Ollama processing. Set `EYE_WAKE_ANIMATION=0` to disable these wake/idle calls while retaining final emotion eyes and bark playback.
4. The listener stops `arecord` and closes its ALSA capture device before remote processing or playback. Gemini uploads the WAV file for verbatim transcription, defaulting to Hungarian (`hu-HU`), then deletes the uploaded file.
5. `connector.py` sends the transcript and emotions shared by the eye and bark manifests to Ollama's `/api/chat` endpoint. The structured response contains exactly one field, such as `{"emotion": "happy"}`. Thinking is disabled, output is limited to 64 tokens, and `OLLAMA_TIMEOUT` defaults to 180 seconds. Ollama requests bypass environment proxies.
6. Once Ollama returns an emotion, the listener calls `/idle` to finish the wake controller before `reaction_dispatch.py` posts the matching GIF and plays the prerecorded WAV with `VOLUME` scaling. The GIF loops until replaced by the next wake animation. If recording contains no detected speech or transcription returns no text, the listener finishes the wake controller and posts the manifest's static `waiting` PNG instead, without calling Ollama or playing a bark. Per-utterance capture/transcription failures are logged and also show the static waiting eye before resuming listening, rather than restarting the container. Ollama errors leave the current image visible. No speech is generated and no TTS server is required.
7. The listener resets the detector, reopens capture, and returns to wake-word detection. Capture and playback never run concurrently in this workflow; wake detection is paused during remote processing and playback. Reopening capture also avoids processing stale audio buffered during a slow request.

## Configuration

The [`../.env.example`](../.env.example) template is used by Compose. Store your local settings in `senses/.env`. Important settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `MIC_ALSA_DEVICE` | `plughw:3,0` | ALSA input device inside the container |
| `WAKE_WORD` | `hey_jarvis` | Wake model path/name in Compose |
| `EYE_WAKE_ANIMATION` | `1` | Set to `0` to disable the wake animation for interference testing |
| `SILENCE_RMS` | `40` | Minimum speech RMS threshold; lower values detect quieter speech but may pick up more background noise |
| `COMMAND_TIMEOUT` | `8` | Seconds to wait for speech after wake |
| `END_SILENCE` | `1.2` | Seconds of silence ending the utterance |
| `CAPTURE_READ_TIMEOUT` | `5` | Maximum wait for a complete PCM frame from ALSA; silence still supplies PCM and does not trigger this watchdog |
| `STT_ENGINE` | `gemini` | Transcription backend (`gemini`, `google`, or `local`) |
| `STT_TIMEOUT` | `60` | Timeout per Gemini HTTP request or Google STT recognition RPC in seconds; automatic SDK retries are disabled |
| `LANGUAGE` | `hu` | Spoken language |
| `GEMINI_API_KEY` | Required by default | Gemini authentication |
| `GEMINI_MODEL` | `gemini-3.5-transcribe` | Transcription model |
| `OLLAMA_URL` | `http://10.6.6.20:11434` | Ollama server base URL, reachable over the LAN |
| `OLLAMA_MODEL` | `gemma4:e4b` | Ollama model for response JSON |
| `OLLAMA_TIMEOUT` | `180` | Ollama HTTP socket timeout in seconds |
| `VOICE_ALSA_DEVICE` | `plughw:CARD=MAX98357A,DEV=0` | ALSA output used by `voice_client.py` |

The custom wake model is bind-mounted from `models/openwakeword/`. This mount is writable because openWakeWord downloads its required feature models (such as the embedding and melspectrogram models) into the same directory on first startup; the files persist on the host for subsequent starts. Eye assets are mounted read-only at `/assets/eyes`; the manifest is `eye_expressions.json`, and each `eyes.<name>.animation` path is relative to that directory. Bark assets are mounted read-only at `/assets/barks`; `barks.json` maps the same emotion names under `sounds` to relative WAV paths in `file`. Standalone Python execution can override these manifest locations with `EYE_EXPRESSIONS_PATH` and `BARKS_PATH`.

## Run and Diagnose

Use the full stack from the `dogi` root:

```sh
sh ./senses/start-senses.sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f microphone
```

Confirm the host's input device with `arecord -l`, then set `MIC_ALSA_DEVICE` in `senses/.env` if needed. If no transcript appears, inspect the microphone logs for wake-word detection, silence thresholds, API errors, and the selected STT engine. If a transcript appears but there is no response, check LAN access to `OLLAMA_URL`, both asset mounts, eye-display health, and ALSA playback through `VOICE_ALSA_DEVICE`.

The logs separate `Speech detected`, `Recording finished`, `Transcribing with`, Gemini upload/transcription stages, and `Waiting for Ollama emotion`, with elapsed times on completed stages. Recording normally waits up to `COMMAND_TIMEOUT` for speech, then records up to `MAX_UTTERANCE` (8 seconds by default); those limits count audio frames. A stalled PCM pipe instead triggers `CAPTURE_READ_TIMEOUT`. Gemini upload, transcription, and deletion are separate requests, each using `STT_TIMEOUT`, so this is not a total utterance deadline. Startup/configuration failures can still exit the process; recovery applies to failures inside an active utterance.

Run the hardware-independent reaction tests from the `dogi` root:

```sh
python -m unittest discover -s senses/microphone/cloud -p test_reactions.py -v
```

`STT_ENGINE=google` uses Google Cloud Speech-to-Text. `STT_ENGINE=local` requires `faster-whisper`, which is not part of the default cloud image dependencies; use the default Gemini engine with the supplied Compose configuration unless the image is extended for local Whisper.

The component's standalone [`build.sh`](build.sh) remains available for microphone-only hardware debugging. The Compose stack is the recommended integrated runtime.