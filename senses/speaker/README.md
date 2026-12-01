# Speaker

The active senses flow plays prerecorded WAVs from `assets/barks`, selected by the same emotion as the eyes. `text-to-bark/voice_client.py --wav FILE` applies `VOLUME` and invokes `aplay`; no TTS server is involved.

Standalone text-to-speech tools are also retained for manual use:

- `text-to-bark/voice_server.py` exposes `/speak` on port 8081 and returns WAV audio as base64 JSON. It uses local `espeak-ng` by default or a configured remote TTS endpoint.
- `text-to-bark/voice_client.py` posts text to the server, decodes the WAV, applies the configured volume, and invokes `aplay` on the selected ALSA output device.

The optional Compose service is named `voice-server` and is enabled only with `--profile tts`. Local bark playback runs in the microphone container and needs `/dev/snd` access and the correct output device.

## API

`POST /speak` accepts JSON such as:

```json
{"prompt":"Szia! Örülök, hogy látlak."}
```

The response contains `text`, `format: "wav"`, and `audio_base64`. `GET /health` reports whether local `espeak-ng` or remote TTS is configured. If `ROBOT_TOKEN` is set on the server, clients must send the same token in `X-Robot-Token`.

## Configuration

Set playback values in `senses/.env`. The TTS-specific values below apply only when the optional `tts` profile is enabled:

| Variable | Default | Purpose |
| --- | --- | --- |
| `VOICE_ALSA_DEVICE` | `plughw:CARD=MAX98357A,DEV=0` | ALSA output used by `voice_client.py` |
| `VOLUME` | `0.10` | Client playback scale; 1.0 leaves the WAV unchanged |
| `TTS_API_URL` | Empty | Remote TTS endpoint; empty selects local `espeak-ng` |
| `TTS_API_KEY` | Empty | Bearer key for remote TTS |
| `TTS_MODEL` | `tts-1` | Remote provider model name |
| `TTS_VOICE` | `alloy` | Remote provider voice |
| `ESPEAK_VOICE` | `en` | Local `espeak-ng` voice |
| `ROBOT_TOKEN` | Empty | Optional shared client/server token |

TTS providers differ in their Hungarian voice support. For manual Hungarian speech, select a provider/voice that supports it; local `espeak-ng` voice availability depends on the image and installed voice data. This does not affect the prerecorded emotion barks.

## Test and Diagnose

Check the host output device with `aplay -l` and set `VOICE_ALSA_DEVICE` to a device accepted by `aplay`. From the `dogi` root, test local bark playback in the running microphone container:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env exec microphone python voice_client.py --wav /assets/barks/wav/bark_happy.wav
```

For manual TTS, start the optional server and run its bundled client:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env --profile tts up -d --build voice-server
docker compose -f senses/docker-compose.yaml --env-file senses/.env --profile tts exec voice-server python3 voice_client.py "Hello, I am the robot dog"
```

If synthesis succeeds but there is no sound, verify `/dev/snd` access, the host audio group, `VOICE_ALSA_DEVICE`, amplifier power/enable wiring, and volume. The standalone [`text-to-bark/build.sh`](text-to-bark/build.sh) is available for isolated speaker-server debugging.