# Qdrant backup (cluster-build#7)

Qdrant runs on the NAS (10.0.0.254), so a snapshot left on the NAS is no backup. Every night at
03:30 `com.lantz.qdrant-backup`, a login agent on defiant, runs `backup.sh`:

1. asks Qdrant for a snapshot of `documents_v3` (about 990K chunks; `COLLECTION` in `backup.sh`,
   to be changed whenever the `documents` alias moves to another collection);
2. downloads it to `~/ai-env/qdrant-backups/documents_v3/` and checks its SHA-256 against Qdrant's;
3. deletes the snapshot from the NAS;
4. keeps the newest 3 on defiant (defiant is itself backed up).

`code_v3` is not backed up: the router re-indexes it in minutes (`POST /api/code/index`). The
sources of `documents_v3` (mini3's staging) are backed up too, but re-embedding them takes days on
the Intel Mini, so the snapshot saves that time.

- Install or update: `./install.sh` (needs the API key in `~/.config/qdrant/api-key`, mode 600).
- Run now: `launchctl kickstart gui/$(id -u)/com.lantz.qdrant-backup`; log
  `~/ai-env/qdrant-backups/backup.log`.
- Settings (environment): `QDRANT_URL`, `COLLECTION`, `DEST`, `KEEP`, `KEY_FILE`.

## Restore

Upload a snapshot; it replaces the collection (stop ingest-watcher on mini3 first, so nothing
writes meanwhile):

```bash
/usr/bin/curl -H "api-key: $(cat ~/.config/qdrant/api-key)" \
  -X POST 'http://10.0.0.254:6333/collections/documents_v3/snapshots/upload?priority=snapshot' \
  -F snapshot=@$HOME/ai-env/qdrant-backups/documents_v3/<name>.snapshot
```

Then check the point count (`GET /collections/documents_v3`) and start ingest-watcher again; its
hourly reconcile and the sidecars bring in anything changed since the snapshot only if those files
change again, so a restore older than a day may need a forced re-ingest of what changed since.
