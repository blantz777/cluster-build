# fm-serve: Apple's on-device model for the router

`fm serve` (macOS 27.2+) serves Apple's Foundation Model as an OpenAI-style Chat Completions API.
The router reaches it as the `apple-defiant` and `apple-shuttle` backends (`role=apple`,
`AppleRouteHandler`), aliases `apple` and `apple-advanced`. Used for short jobs that would
otherwise take an Ollama slot: Spock's conversation titles and summaries, mealie-helper's recipe
tags (spock#2, spock#3, mealie-helper#2).

| Host | Model | Context | Bind | `cluster.properties` |
|---|---|---|---|---|
| defiant | AFM 3 Core | ~4K tokens | `127.0.0.1:1976` (the router runs there) | `cluster.apple.defiant.url` |
| shuttle | AFM 3 Core Advanced | ~8K tokens | `0.0.0.0:1976` (LAN, no auth) | `cluster.apple.shuttle.url` |

A request goes to the first healthy backend its prompt fits (about 3.2 bytes a token, plus room
for the reply), so short jobs run on defiant and longer ones on shuttle; `apple-advanced` tries the
larger model first. Leave a URL blank to turn that backend off.

## Install (once per Mac, in a login session there)

```bash
sudo fm license            # accept Apple's terms, once per Mac
cd ~/git/ai/cluster-build/ops/fm-serve
./install.sh loopback      # on defiant
./install.sh lan           # on shuttle
```

It's a login agent (`~/Library/LaunchAgents/net.blantz.fm-serve.plist`), not a daemon: the
on-device model needs the user's session. Logs: `~/fm-serve/logs/server.log`.

```bash
launchctl kickstart -k gui/$(id -u)/net.blantz.fm-serve   # restart
./install.sh --remove                                     # stop and remove
/usr/bin/curl -s http://127.0.0.1:1976/health             # {"models":[{"name":"system","available":true},…]}
```

## Notes

- `fm serve` also lists `pcc` (Private Cloud Compute, Apple's servers). The router never routes to
  it: the backends allow only `system` (`backends[*].models`).
- It streams unless a request says `"stream": false`; the router always sends that. It refuses
  `reasoning_effort` for `system`, so the router drops that field.
- shuttle is a ChannelsDVR server first. A test on 2026-11-16 showed no swap under a Channels
  stream with `fm serve` answering; watch memory there before adding more work.
- `response_format` with a JSON schema works (guided generation); images in `image_url` parts are
  accepted.
