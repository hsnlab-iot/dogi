# Microphone

The microphone service owns the listen-to-reaction path: ALSA capture, local wake-word detection, speech transcription, Ollama response generation, and dispatch to the eye display and speaker.

## Runtime Flow

1. `listen.py` reads 16 kHz mono frames from the configured ALSA capture device.
2. `openwakeword` evaluates the local `hey_doggy_25000steps.onnx` model. The default score threshold is `0.5`.
3. After wake, the service calls `POST /wake` on the eye-model API and records one utterance. Recording ends after `0.8` seconds of silence, at an 8-second maximum; it waits up to 4 seconds for speech to start.
4. Gemini uploads the WAV file for verbatim transcription, defaulting to Hungarian (`hu-HU`), then deletes the uploaded file.
5. `connector.py` sends the transcript and allowed eye-expression names to Ollama's `/api/chat` endpoint. The structured response must contain only an allowed `eye_expression` and non-empty `speech` of at most 240 characters.
6. `reaction_dispatch.py` loads the matching GIF from the expression manifest, posts it to the eye display, and launches `voice_client.py` to request and play the generated speech.
7. The listener calls `/idle` to stop the wake animation and returns to wake-word detection.

## Configuration

The [`../.env.example`](../.env.example) template is used by Compose. Store your local settings in `senses/.env`. Important settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `MIC_ALSA_DEVICE` | `plughw:3,0` | ALSA input device inside the container |
| `WAKE_WORD` | `/models/openwakeword/hey_doggy_25000steps.onnx` | Wake model path/name |
| `STT_ENGINE` | `gemini` | Transcription backend (`gemini`, `google`, or `local`) |
| `LANGUAGE` | `hu` | Spoken language |
| `GEMINI_API_KEY` | Required by default | Gemini authentication |
| `GEMINI_MODEL` | `gemini-3.5-transcribe` | Transcription model |
| `OLLAMA_URL` | `http://10.6.6.20:11434` | Ollama server base URL, reachable over the LAN |
| `OLLAMA_MODEL` | `gemma4:e4b` | Ollama model for response JSON |
| `VOICE_ALSA_DEVICE` | `plughw:CARD=MAX98357A,DEV=0` | ALSA output used by `voice_client.py` |

The custom wake model is bind-mounted from `models/openwakeword/`. This mount is writable because openWakeWord downloads its required feature models (such as the embedding and melspectrogram models) into the same directory on first startup; the files persist on the host for subsequent starts. Eye assets are mounted read-only at `/assets/eyes`; the manifest is `eye_expressions.json`, and each `eyes.<name>.animation` path is relative to that directory.

## Run and Diagnose

Use the full stack from the `dogi` root:

```sh
sh ./senses/start-senses.sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f microphone
```

Confirm the host's input device with `arecord -l`, then set `MIC_ALSA_DEVICE` in `senses/.env` if needed. If no transcript appears, inspect the microphone logs for wake-word detection, silence thresholds, API errors, and the selected STT engine. If a transcript appears but there is no response, check LAN access to `OLLAMA_URL`, the expression manifest mount, and the eye/speaker service health.

`STT_ENGINE=google` uses Google Cloud Speech-to-Text. `STT_ENGINE=local` requires `faster-whisper`, which is not part of the default cloud image dependencies; use the default Gemini engine with the supplied Compose configuration unless the image is extended for local Whisper.

The component's standalone [`build.sh`](build.sh) remains available for microphone-only hardware debugging. The Compose stack is the recommended integrated runtime.