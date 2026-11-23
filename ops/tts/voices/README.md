# Voices

Each voice is a reference clip and its transcript. The router sends both with every request
(`tts.voices.<name>.*` in Ai-router's `tts.properties`), and Qwen3-TTS Base speaks new text in that
voice, so it sounds the same every time.

## spock (cluster-build#19, chosen 2026-11-23)

Made with `mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-bf16` (mlx-audio 0.6.7) from this
description, then kept as `spock.wav` (transcript `spock.txt`):

> A low, smooth but gravelly, slightly nasal male voice, middle-aged, American. Very controlled
> and logical, crisp consonants, flat intonation, quietly authoritative, unhurried.

A designed voice, not a copy of any real person's. VoiceDesign makes a new voice on every call, so
to change it, render the description again until a take is right and replace the clip and its
transcript together.
