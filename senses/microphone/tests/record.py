#!/usr/bin/env python3
"""Record a short WAV clip from a Raspberry Pi ALSA capture device."""

import argparse
import os
from pathlib import Path
import subprocess


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--device",
        default=os.getenv("ALSA_DEVICE", "plughw:CARD=sndrpigooglevoi,DEV=0"),
        help="ALSA capture device (default: ALSA_DEVICE or default)",
    )
    parser.add_argument(
        "--seconds", type=int, default=5, help="clip length in seconds (default: 5)"
    )
    parser.add_argument(
        "--output", type=Path, default=Path("recording.wav"),
        help="output WAV path (default: recording.wav)",
    )
    parser.add_argument(
        "--sample-rate", type=int, default=48000,
        help="sample rate in Hz (default: 48000 for the Pi I2S card)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.seconds <= 0:
        raise SystemExit("--seconds must be greater than zero")

    command = [
        "arecord",
        "-D", args.device,
        "-d", str(args.seconds),
        "-t", "wav",
        "-f", "S32_LE",
        "-r", str(args.sample_rate),
        "-c", "2",
        str(args.output),
    ]

    print("Recording {} seconds from {} to {}...".format(
        args.seconds, args.device, args.output
    ))
    try:
        subprocess.run(command, check=True)
    except FileNotFoundError as exc:
        raise SystemExit("arecord is missing; install it with: sudo apt install alsa-utils") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            "Recording failed. Check that ALSA device {!r} supports capture."
            .format(args.device)
        ) from exc

    print("Saved {}".format(args.output))


if __name__ == "__main__":
    main()