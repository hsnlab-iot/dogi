# Senses Stack

The senses stack listens for the robot's wake word, transcribes one spoken request, and chooses one emotion to display matching eyes and play a prerecorded bark. The stack is orchestrated by [`docker-compose.yaml`](docker-compose.yaml) in this directory.

## Request Flow

```mermaid
flowchart LR
    Mic[Microphone and wake-word detector] -->|utterance audio| STT[Gemini transcription]
    STT -->|Hungarian transcript| LLM[Ollama on LAN]
    LLM -->|emotion JSON| Dispatch[Reaction dispatcher]
    Dispatch -->|GIF bytes| Display[Eye display on port 8090]
    Dispatch -->|matching local WAV| Client[voice_client.py]
    Client -->|ALSA playback| Speaker[Speaker]
    Mic -->|wake and idle| EyeModel[Eye-model API on port 8080]
    EyeModel -->|wake GIF| Display
```

1. The microphone service reads audio from ALSA and detects the model selected by `WAKE_WORD` (Compose defaults to `hey_jarvis`; a custom ONNX path is also supported).
2. On wake, it triggers the eye-model API's `/wake` endpoint and captures one utterance. The defaults allow up to 8 seconds of speech, wait up to 8 seconds for speech to begin, and stop after 1.2 seconds of silence. The minimum speech RMS threshold is 40. Tune these with `COMMAND_TIMEOUT`, `END_SILENCE`, and `SILENCE_RMS` in `senses/.env`.
3. Gemini transcribes the audio. The default language is Hungarian (`hu` / `hu-HU`), and the uploaded audio file is deleted after transcription.
4. The connector sends the transcript and emotions available in both manifests to Ollama. The response contains only one field, for example `{"emotion": "happy"}`; no speech is generated.
5. The dispatcher uses the same emotion key in `assets/eyes/eye_expressions.json` and `assets/barks/barks.json`. It posts the selected GIF to the SPI display service, then runs `voice_client.py --wav` to play the matching local WAV through ALSA at the configured `VOLUME`.
6. The wake animation continues through transcription and Ollama processing. Once the emotion is ready, the listener stops the wake sender through `/idle` before posting the selected GIF. The emotion GIF loops until the next wake word replaces it. Keep `EYE_WAKE_ANIMATION=1` in `senses/.env` for this handoff; `0` disables the wake animation while retaining final emotion eyes and bark playback.

After recording an utterance, the microphone releases its ALSA capture device until processing and bark playback finish. This avoids simultaneous capture/playback on the shared I2S interface and stale capture buffering during network waits. Ollama thinking is disabled for emotion selection, generation is limited to 64 tokens, and the HTTP socket timeout is configurable with `OLLAMA_TIMEOUT` (default: 180 seconds).

If no speech is detected after wake, or transcription produces no text, the display switches to the static waiting eye without playing a bark. It remains visible until the next display update.

## Services

| Compose service | Purpose | Host port |
| --- | --- | ---: |
| `microphone` | Wake-word detection, recording, transcription, Ollama request, reaction dispatch | - |
| `eye-model` | Wake/idle animation controller and optional eye-generation API | 8080 |
| `eye-display` | Physical SPI/GPIO display; accepts GIF or image data at `/display` | 8090 |
| `voice-server` | Optional `tts` profile only; text-to-speech API at `/speak` | 8081 |

Only `microphone`, `eye-model`, and `eye-display` start by default. The microphone container runs the voice client's local `--wav` playback path, receives `/dev/snd`, and uses `VOICE_ALSA_DEVICE`. Emotion reactions do not call or depend on the voice server. Manual TTS tools remain available through the `tts` profile; see the [speaker guide](speaker/README.md).

## Start and Stop

The launcher checks the active overlay list before loading `googlevoicehat-soundcard`, sets GPIO 16 high for the amplifier, and runs `dtparam spi=on` if `/dev/spidev0.0` is missing. If SPI remains unavailable, it stops with a reboot hint rather than starting a display container that cannot access the device. Check ALSA card names on the Pi with `arecord -l` and `aplay -l`; if the defaults do not match, set `MIC_ALSA_DEVICE` and `VOICE_ALSA_DEVICE` in `senses/.env`.

From the `dogi` repository root, copy `senses/.env.example` to `senses/.env`, set `GEMINI_API_KEY`, and verify `OLLAMA_URL` points to the Ollama host reachable from the Pi. The default is `http://10.6.6.20:11434` with model `gemma4:e4b`.

```sh
sh ./senses/start-senses.sh
```

Useful Compose commands, run from the `dogi` root:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env ps
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f microphone
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f eye-display eye-model
docker compose -f senses/docker-compose.yaml --env-file senses/.env down
```

The eye-model web UI is at `http://<pi-address>:8080/`; the default stack has `/health` endpoints on ports 8080 and 8090. The optional TTS profile adds port 8081. The launcher starts Compose in detached mode and returns after startup; services continue running after Ctrl+C or closing the terminal. Use `logs -f` above to follow logs; Ctrl+C then stops only the log viewer. Use `down` above to stop the stack.

## Configuration

The [`.env.example`](.env.example) in this directory lists supported overrides. The most common are:

| Variable | Default | Used by |
| --- | --- | --- |
| `GEMINI_API_KEY` | Required | Microphone transcription |
| `GEMINI_MODEL` | `gemini-3.5-transcribe` | Microphone transcription |
| `OLLAMA_URL` | `http://10.6.6.20:11434` | Reaction generation |
| `OLLAMA_MODEL` | `gemma4:e4b` | Reaction generation |
| `OLLAMA_TIMEOUT` | `180` | Ollama HTTP socket timeout in seconds |
| `WAKE_WORD` | `hey_jarvis` | Wake model name or custom ONNX path |
| `MIC_ALSA_DEVICE` | `plughw:3,0` | Microphone capture |
| `VOICE_ALSA_DEVICE` | `plughw:CARD=MAX98357A,DEV=0` | Bark playback |
| `VOLUME` | `0.10` | WAV amplitude multiplier |
| `TTS_API_URL` | Empty; use local `espeak-ng` | Optional `tts` profile only |
| `ROBOT_TOKEN` | Empty; authentication disabled | Optional TTS server/client shared token |

The default microphone flow does not use `TTS_API_URL` or `ROBOT_TOKEN`. When using manual TTS with `ROBOT_TOKEN`, use the same value for the server and client. Keep `senses/.env` out of version control; it can contain service credentials.

## Component Guides

- [Microphone](microphone/README.md): wake-word detection, audio capture, speech transcription, and reaction generation.
- [Display](display/README.md): eye-model API, expression manifest, GIF display service, and hardware setup.
- [Speaker](speaker/README.md): text-to-speech API, playback client, ALSA routing, and tests.