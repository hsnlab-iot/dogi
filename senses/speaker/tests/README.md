# Raspberry Pi amplifier sound test

This container uses the Pi Linux ALSA I2S driver. It does not use the ESP32 `machine.I2S` API.

## Pi setup

The Pi currently detects card 3 as `sndrpihifiberry`, using the PCM5102A/HifiBerry DAC driver. For a MAX98357A module, this card name can still be the kernel I2S card name, but it should be verified at the host first:

```bash
aplay -D plughw:CARD=sndrpihifiberry,DEV=0 test.wav
```

The module's VIN, GND, BCLK (GPIO 18), LRC (GPIO 19), and DIN (GPIO 21) pins must match the existing wiring. SD normally enables/shuts down the amplifier: tie SD to 3.3 V or VIN to enable it. Leaving SD floating is not recommended because shutdown behavior depends on the module. GAIN floating gives the module's stated 9 dB gain setting.

Useful host checks:

```bash
aplay -l
aplay -L
speaker-test -t wav -c 2
```

## Build and run

```bash
cd ~/speaker
docker build -t rpi-amplifier-test .

docker run --rm -it --device /dev/snd --group-add audio rpi-amplifier-test

docker run --rm -it --device /dev/snd --group-add audio \
  rpi-amplifier-test python3 pi_main.py
```

Set a known ALSA device with `-e ALSA_DEVICE=<name>`, a lower tone level with `-e VOLUME=0.10`, or loop WAV playback with `-e LOOP=1`.

The Pi's ALSA device can be checked and copied from `aplay -l`. To send the same WAV repeatedly, use `-e LOOP=1`. 
