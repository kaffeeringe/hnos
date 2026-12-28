# hnos

Mastodon-Bot, der stündlich einen beliebten HackerNews-Beitrag zu Open Source auf
Mastodon postet (deutscher Text, Hashtag #OpenSource).

## Aufbau

- `workflows/hn_opensource.py` – Workflow `hn-opensource-bot` (Mistral Workflows SDK):
  1. Top-Stories der [HN API](https://github.com/HackerNews/API) abrufen (Filter: Score ≥ 100)
  2. bereits gepostete Story-IDs aus den letzten Posts des Accounts auslesen
     (versteckter Marker `?hn=<id>` in jedem Post)
  3. Mistral-Modell wählt die passende Open-Source-Story und schreibt den deutschen Posttext
  4. Post via Mastodon-REST-API (`POST /api/v1/statuses`), Idempotency-Key pro Story-ID
- `entrypoints/worker.py` – Worker-Einstiegspunkt für Managed Deployments
- `Dockerfile` – Worker-Image (Start per `CMD`)

`dry_run: true` (Standard) schreibt nichts, sondern gibt nur den erzeugten Text zurück.

## Environment / Secrets (Workspace)

| Variable | Bedeutung |
| --- | --- |
| `MASTODON_TOKEN` | Access-Token des Bot-Accounts (Scope `write:statuses`) |
| `MASTODON_ACCOUNT_ID` | Account-ID für den Dubletten-Check |
| `MASTODON_BASE_URL` | optional, Default `https://mastodon.social` |
| `HN_BASE_URL` | optional, Default HN Firebase API |

## Lokal testen

```bash
uv sync
uv run pytest
uv run python -m entrypoints.worker
```

## Ausführen (beispielhafter Probelauf)

```bash
curl -X POST https://api.mistral.ai/v1/workflows/hn-opensource-bot/execute \
  -H "Authorization: Bearer $MISTRAL_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"input": {"dry_run": true}}'
```

Der Stunden-Schedule wird mit dem Input `{"dry_run": false}` angelegt.
