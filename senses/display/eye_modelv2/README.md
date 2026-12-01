# Dogzilla Eye Model

For the integrated Pi deployment, see the [senses overview](../../README.md) and [display guide](../README.md). This page contains additional notes about the eye-model image-generation prototype.

Lightweight Dockerized text-to-image-style prototype for the 240x240 circular GC9A01A display.

The service has two modes:

- **Local**: a deterministic prompt-aware procedural eye renderer. It needs no model download or GPU and stays below 4 GB.
- **Remote**: uses Pollinations as the default keyless 240x240 image endpoint. A server-side bearer API key is optional for higher limits or authenticated/custom providers.

## Run on Windows/Docker Desktop

From the `dogi` repository root:

```powershell
docker build -t dogzilla-eye-model senses/display/eye_modelv2
docker run --rm -p 8080:8080 `
  -e PI_DISPLAY_URL=http://192.168.1.248:8090 `
  dogzilla-eye-model
```

Open `http://localhost:8080`.

The container is roughly 300–500 MB and generation happens in milliseconds.

## Wake Animation

The image includes `eyes/gif/eye_waiting.gif`. `POST /wake` uploads that GIF once to the configured Pi display at `PI_DISPLAY_URL`; the display loops it locally until another image or GIF replaces it. Use `WAKE_GIF_PATH` to select another file available inside the container. The microphone listener triggers `/wake` after detecting its wake word and calls `/idle` before posting the emotion selected by Ollama. `/idle` resets the wake-cycle state without clearing the display.

## Run the Pi display bridge

On the Raspberry Pi, from the `dogi` repository root:

```bash
sudo docker build -t dogzilla-eye-display senses/display/eye_display
sudo docker run --rm -it -p 8090:8090 \
  --device /dev/spidev0.0 --device /dev/gpiochip0 \
  dogzilla-eye-display
```

Set `PI_DISPLAY_URL=http://<PI_IP_ADDRESS>:8090` when running the eye-model image by itself. Compose sets it to `http://eye-display:8090` automatically.

### Default remote provider

The default URL now uses the current Pollinations unified API. Basic unauthenticated availability varies; transient 503/502/504 responses are retried twice, and the app then falls back to the lightweight local eye renderer.

Pollinations serves generated images from:

```text
https://gen.pollinations.ai/image/{prompt}?width=240&height=240&nologo=true
```

For authenticated Pollinations access, create a secret key (`sk_` prefix) at <https://enter.pollinations.ai/keys>. Enter it in the **Remote API key** field or send `remote_api_key` in `/generate`. Keys work as `Authorization: Bearer <key>` or, for some custom endpoints, `?key=<key>`; never put secret keys into frontend source code or commit them to Git.

**Claude image-generation note:** Anthropic Claude does not provide a raster image-generation endpoint. Claude can understand images and generate text, including enhanced image prompts, but the resulting pixels require a dedicated image model. Use Claude as a prompt planner, or use the Anthropic key in a separate Claude integration, rather than setting it as a generic image API key.

### Remote mode

```powershell
docker run --rm -p 8080:8080 `
  -e GENERATION_MODE=remote `
  -e REMOTE_IMAGE_URL=https://api.example.com/v1/images/generations `
  -e REMOTE_API_KEY=your-server-side-key `
  -e REMOTE_MODEL=your-model-name `
  -e PI_DISPLAY_URL=http://192.168.1.248:8090 `
  dogzilla-eye-model
```

The remote endpoint receives JSON with `prompt`, `width`, `height`, `circular`, and optionally `model`. It may return a PNG/JPEG body, JSON `b64_json`, OpenAI-style `data[0].b64_json`, `data[0].url`, or `image` base64 data.

Every setting can also be sent directly in the `/generate` JSON body: `mode`, `pi_display_url`, `remote_image_url`, `remote_api_key`, `remote_model`, and `remote_timeout`. Environment variables remain optional defaults.
