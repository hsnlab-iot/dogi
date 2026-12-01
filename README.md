# dogi
DOGZILLA mods

Project documentation (control plane): [cloud/control/docs/README.md](cloud/control/docs/README.md)

The microphone, eye display, and speaker architecture and operating guides are in [senses/README.md](senses/README.md), with separate [microphone](senses/microphone/README.md), [display](senses/display/README.md), and [speaker](senses/speaker/README.md) references.

## Senses stack

On the Raspberry Pi, copy `senses/.env.example` to `senses/.env` and set `GEMINI_API_KEY`. The launcher checks whether the audio overlays and SPI device are already active, applies missing hardware settings, then starts all four services:

```sh
sh ./senses/start-senses.sh
```

This builds and starts the eye display (`8090`), eye-model API (`8080`), voice server (`8081`), and microphone listener. Use `docker compose -f senses/docker-compose.yaml --env-file senses/.env down` to stop the stack. Individual service build scripts remain available for isolated hardware debugging.
