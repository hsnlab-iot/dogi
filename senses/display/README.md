# Display

The display component has two services with different jobs:

- `eye-model` is the HTTP API on port 8080. It starts/stops the wake animation and also provides an optional prompt-to-image demo.
- `eye-display` is the physical SPI/GPIO bridge on port 8090. It draws incoming PNG/JPEG/GIF image data on the GC9A01A display.

Both services are part of the [`../docker-compose.yaml`](../docker-compose.yaml) stack.

## Expression Path

The canonical manifest is [`../assets/eyes/eye_expressions.json`](../assets/eyes/eye_expressions.json). It maps expression names such as `happy`, `thinking`, or `waiting` to animation and still image paths. Paths are relative to `senses/assets/eyes/`.

The microphone's reaction dispatcher reads the selected animation and sends the GIF bytes to `POST http://eye-display:8090/display`. The display bridge iterates the GIF frames until the animation finishes. The manifest is mounted read-only into the microphone container at `/assets/eyes`.

## APIs

### Eye-model API (`8080`)

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Health and generation-mode status |
| `/wake` | POST | Start the looping wake animation on the physical display |
| `/idle` | POST | Stop the wake animation |
| `/generate` | POST | Generate a prompt-based image and optionally forward it to the physical display |

`/idle` signals the animation to stop and waits for any in-flight display request to finish. It does not cancel the HTTP request midway through the display server's response. Frame delays are interruptible, so stopping does not wait for the rest of the animation loop.

`/generate` accepts a JSON object with `prompt`; optional fields include `mode` (`local` or `remote`), `pi_display_url`, and remote provider settings. The default remote provider can fall back to a local procedural rendering if generation fails. See [`eye_modelv2/README.md`](eye_modelv2/README.md) for provider-specific details.

### Physical display (`8090`)

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Confirm the display server responds |
| `/display` | POST | Draw an image from the raw request body; GIF animation is supported |

The API is intended for services on the Compose network. Exposed host ports are available for diagnostics and the eye-model web UI.

## Hardware and Troubleshooting

The physical display image needs access to `/dev/spidev0.0` and `/dev/gpiochip0`; Compose passes both devices through. The `senses/start-senses.sh` launcher enables SPI with `dtparam spi=on` when `/dev/spidev0.0` is absent, and checks for the device again before starting Compose. Check that `/dev/spidev0.0` and `/dev/gpiochip0` exist on the host. Then inspect service status and logs from the `dogi` repository root:

```sh
docker compose -f senses/docker-compose.yaml --env-file senses/.env ps eye-display eye-model
docker compose -f senses/docker-compose.yaml --env-file senses/.env logs -f eye-display eye-model
```

If the eye-model API is healthy but the physical display is blank, check the `eye-display` health endpoint, SPI/GPIO wiring and device permissions. If a selected expression fails, confirm that its manifest entry has an `animation` path and that the corresponding GIF exists under `senses/assets/eyes/`.