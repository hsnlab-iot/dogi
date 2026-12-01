# Display

The display component has two services with different jobs:

- `eye-model` is the HTTP API on port 8080. It starts/stops the wake animation and also provides an optional prompt-to-image demo.
- `eye-display` is the physical SPI/GPIO bridge on port 8090. It draws incoming PNG/JPEG/GIF image data on the GC9A01A display.

Both services are part of the [`../docker-compose.yaml`](../docker-compose.yaml) stack.

## Expression Path

The canonical manifest is [`../assets/eyes/eye_expressions.json`](../assets/eyes/eye_expressions.json). It maps expression names such as `happy`, `thinking`, or `waiting` to animation and still image paths. Paths are relative to `senses/assets/eyes/`.

The microphone's reaction dispatcher reads the selected animation and sends the GIF bytes to `POST http://eye-display:8090/display`. A single background display worker loops the GIF until a new image or GIF replaces it. Static images remain visible without repeated redraws. The request returns after scheduling the image, without waiting for an animation cycle. The manifest is mounted read-only into the microphone container at `/assets/eyes`.

On a new wake word, the eye-model service uploads the wake GIF once, replacing the previous emotion. The same background display worker loops both wake and emotion GIFs; there is no per-frame HTTP streaming. The wake animation continues through recording, transcription, and Ollama processing. Once an emotion is available, the listener finishes the wake controller before posting the emotion GIF, preventing a late wake upload from overwriting the selected emotion. That GIF keeps looping while the listener waits for the next wake word.

## APIs

### Eye-model API (`8080`)

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Health and generation-mode status |
| `/wake` | POST | Start the looping wake animation on the physical display |
| `/idle` | POST | Finish the wake controller before replacing the locally looping GIF |
| `/generate` | POST | Generate a prompt-based image and optionally forward it to the physical display |

`/wake` waits for the GIF upload to finish before marking the wake cycle active. A shared lock serializes it with `/idle`, which resets that state without any background wake task or per-frame sender. The display continues its local animation until the next image or GIF replaces it; `/idle` does not clear or freeze the display.

`/generate` accepts a JSON object with `prompt`; optional fields include `mode` (`local` or `remote`), `pi_display_url`, and remote provider settings. The default remote provider can fall back to a local procedural rendering if generation fails. See [`eye_modelv2/README.md`](eye_modelv2/README.md) for provider-specific details.

### Physical display (`8090`)

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Confirm the display server responds |
| `/display` | POST | Replace the current display with an image or continuously looping GIF |

The API is intended for services on the Compose network. Exposed host ports are available for diagnostics and the eye-model web UI.

## Hardware and Troubleshooting

The physical display image needs access to `/dev/spidev0.0` and `/dev/gpiochip0`; Compose passes both devices through. The `senses/start-senses.sh` launcher enables SPI with `dtparam spi=on` when `/dev/spidev0.0` is absent, and checks for the device again before starting Compose. Check that `/dev/spidev0.0` and `/dev/gpiochip0` exist on the host. Then inspect service status and logs from the `dogi` repository root:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env ps eye-display eye-model
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f eye-display eye-model
```

If the eye-model API is healthy but the physical display is blank, check the `eye-display` health endpoint, SPI/GPIO wiring and device permissions. If a selected expression fails, confirm that its manifest entry has an `animation` path and that the corresponding GIF exists under `senses/assets/eyes/`.

Run the hardware-independent display tests from the `dogi` root:

```sh
python -m unittest discover -s senses/display/eye_display -p test_display.py -v
```