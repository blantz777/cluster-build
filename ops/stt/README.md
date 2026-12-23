# stt: speech to text for Spock's dictation

`stt-serve` is a small Swift program that runs Apple's on-device speech recognizer
(`SpeechAnalyzer` / `SpeechTranscriber`, macOS 26+) behind a WebSocket on defiant's loopback.
Spock's 🎤 button streams the microphone to it, through Spock's server, and shows the words as they
come (spock#13). Audio and text never leave defiant: the model runs on the Neural Engine, and the
language model is downloaded once by macOS.

```
Spock (browser) ── wss://<spock>/api/stt: 16 kHz mono PCM, then "end"
   → Spock's server (speech/DictationRelay, spock.stt.url = cluster.stt.url)
   → stt-serve ws://127.0.0.1:1977/ → {"type":"partial"|"final","text"}, then {"type":"done"}
```

The protocol is in the header of `Sources/stt-serve/main.swift`. Each socket is one dictation, at
most 10 minutes of audio. Partial words arrive about a second after they're spoken
(`.fastResults`; without it they came in 4-second batches). A finished phrase (`final`) comes when
the speaker pauses.

## Install (on defiant, in a login session)

```bash
cd ~/git/ai/cluster-build/ops/stt
./install.sh            # swift build, copy to ~/ai-env/stt, agent, check it listens
./install.sh --remove   # stop it and remove the agent
```

It's a login agent (`~/Library/LaunchAgents/net.blantz.stt.plist`) running `~/ai-env/stt/stt-serve
1977` with `STT_LOCALE` (en-US; `STT_LOCALE=… ./install.sh` for another language). Logs:
`~/ai-env/stt/logs/stt.log`, one line per dictation (seconds of audio, wall time).

```bash
launchctl kickstart -k gui/$(id -u)/net.blantz.stt      # restart
/usr/bin/curl -s http://defiant.blantz.net:8083/api/stt/health   # through Spock: {"enabled","up"}
```

## Notes

- Loopback only (`requiredInterfaceType = .loopback`): it has no auth. Spock's relay accepts the
  socket only from Spock's own page (Spring's same-origin check).
- The microphone needs an HTTPS page (browsers allow `getUserMedia` only on secure pages, or
  localhost), so dictation from another device needs Spock behind HTTPS.
- Checked 2026-11-26: `say` clips at 16 and 48 kHz were transcribed correctly, both straight to
  stt-serve and through Spock's relay in the browser (with the clip in place of the microphone).
