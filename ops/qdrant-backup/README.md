# Qdrant backup (cluster-build#7)

Qdrant runs on the NAS (10.0.0.254), so a snapshot left on the NAS is no backup. Every night at
03:30 `net.blantz.qdrant-backup`, a login agent on defiant, runs `backup.sh`:

1. asks Qdrant for a snapshot of each collection (`documents_v4` is about 760K chunks);
2. downloads it to `~/ai-env/qdrant-backups/<collection>/` and checks its SHA-256 against Qdrant's;
3. deletes the snapshot from the NAS;
4. keeps the newest 3 on defiant (defiant is itself backed up).

Which collections: every alias's target (`documents` → `documents_v4`, so an alias move needs no
edit here), every collection declared in `cluster.properties` (`cluster.rag.collections.*`,
ingest-watcher#12: `reference_v1` today; read by `ops/qdrant/declared.py` from the installed
`~/ai-env/cluster/cluster.properties`, so a declared collection is backed up whether or not its
alias exists or already names that version), plus `EXTRA`, default `bible` (45,771 points, filled by a script) and `code_v3`
(no longer re-indexed in minutes now that Qwen3 embeds it through the reranker). Each snapshot has a
`.points` file beside it with the point count when it was taken. One collection failing doesn't
stop the others, and the run exits 1. A declared collection that Qdrant does not have is such a
failure (the log says `FAILED`, the *Qdrant backup old* alert follows): a backup that covers less
than the configuration says must not look healthy (cluster-build#45). It happens for a night when a
declaration reaches defiant's installed `cluster.properties` before ingest-watcher has started with
it and created the collection; deploy ingest-watcher first (ingest-watcher's
`Named_Collections_Rollout.md`). The sources of `documents_v4` (mini3's staging) are backed up
too, but re-embedding them takes days on the Intel Mini, so the snapshot saves that time.

The router's own state (`~/ai-env/router`: `memory/`, `feedback.jsonl`, `jobs.yaml`) lives on
defiant, which is in Time Machine, so it is backed up with the rest of `~/ai-env`; nothing here
copies it.

## Checking it

- **Restore test, monthly** (`restore-test.sh`, login agent `net.blantz.qdrant-restore-test`, the
  1st at 05:00): uploads one collection's newest snapshot into a scratch collection on the NAS
  (`restoretest_<collection>`, never the live one; one collection a month, in turn), checks its
  point count equals the `.points` file, deletes it. Log `~/ai-env/qdrant-backups/restore-test.log`.
  Run it for one now: `restore-test.sh bible` (about 40 s; `documents_v4` takes much longer).
  First run 2026-12-18: `bible`, 45,771 points restored, as backed up.
- **Alerts** (`ops/monitoring/grafana/alerts.py`, from `qdrant_backup_*` and `qdrant_restore_test_*`
  in defiant's textfile directory): *Qdrant backup old* (a collection's newest good snapshot over
  36 hours), *Qdrant restore test failed*, *Qdrant restore test not run* (none passed for 40 days).

- Install or update: `./install.sh` (both agents) (needs the API key in `~/.config/qdrant/api-key`, mode 600).
- Run now: `launchctl kickstart gui/$(id -u)/net.blantz.qdrant-backup`; log
  `~/ai-env/qdrant-backups/backup.log`.
- Settings (environment): `QDRANT_URL`, `COLLECTIONS` (overrides the list), `EXTRA`, `ROOT`, `KEEP`, `KEY_FILE`.

## Restore

Upload a snapshot; it replaces the collection (stop ingest-watcher on mini3 first, so nothing
writes meanwhile):

```bash
/usr/bin/curl -H "api-key: $(cat ~/.config/qdrant/api-key)" \
  -X POST 'http://10.0.0.254:6333/collections/documents_v4/snapshots/upload?priority=snapshot' \
  -F snapshot=@$HOME/ai-env/qdrant-backups/documents_v4/<name>.snapshot
```

Then check the point count (`GET /collections/documents_v4`) and start ingest-watcher again; its
hourly reconcile and the sidecars bring in anything changed since the snapshot only if those files
change again, so a restore older than a day may need a forced re-ingest of what changed since.
