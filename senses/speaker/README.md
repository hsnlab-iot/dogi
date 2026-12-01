# Speaker

The speaker component is split into a text-to-speech HTTP server and a playback client:

- `text-to-bark/voice_server.py` exposes `/speak` on port 8081 and returns WAV audio as base64 JSON. It uses local `espeak-ng` by default or a configured remote TTS endpoint.
- `text-to-bark/voice_client.py` posts text to the server, decodes the WAV, applies the configured volume, and invokes `aplay` on the selected ALSA output device.

The integrated Compose service is named `voice-server`. The microphone container runs the client, so the client container also needs `/dev/snd` access and the correct output device.

## API

`POST /speak` accepts JSON such as:

```json
{"prompt":"Szia! Örülök, hogy látlak."}
```

The response contains `text`, `format: "wav"`, and `audio_base64`. `GET /health` reports whether local `espeak-ng` or remote TTS is configured. If `ROBOT_TOKEN` is set on the server, clients must send the same token in `X-Robot-Token`.

## Configuration

Set these values in `senses/.env` before starting Compose:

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

TTS providers differ in their Hungarian voice support. The generated reply is Hungarian by default, so select a provider/voice that supports it; local `espeak-ng` voice availability depends on the image and installed voice data.

## Test and Diagnose

Check the host output device with `aplay -l` and set `VOICE_ALSA_DEVICE` to a device accepted by `aplay`. Start the stack and inspect the server:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f voice-server
```

Test playback through the same container and device used by the microphone listener:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env exec microphone python voice_client.py "Hello, I am the robot dog"
```

If synthesis succeeds but there is no sound, verify `/dev/snd` access, the host audio group, `VOICE_ALSA_DEVICE`, amplifier power/enable wiring, and volume. The standalone [`text-to-bark/build.sh`](text-to-bark/build.sh) is available for isolated speaker-server debugging.