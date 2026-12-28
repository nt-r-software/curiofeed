# CurioFeed 0.1

A local reading desk for research and articles: discover, save and classify
ideas. It suggests; you decide. It never publishes anything.

- Python / FastAPI, SQLite, server-rendered responsive dashboard
- RSS 2.0 and Atom import from bundled, **fictional** fixtures
- Idempotent ingest API and an importable n8n workflow
- Tag suggestions (keyword rules), confirmed tags, search, notes, status
- Optional summaries, **off by default**
- No API keys, no paid services, no cloud

![Library, desktop](docs/screenshots/library-desktop.png)

| Library (mobile) | How it works (mobile) |
| --- | --- |
| <img src="docs/screenshots/library-mobile.png" width="260" alt="Library on mobile"> | <img src="docs/screenshots/how-it-works-mobile.png" width="260" alt="How it works on mobile"> |

## Run

With Docker Compose (the first build downloads images and packages):

```bash
docker compose up --build
```

Or with Python 3.13:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://localhost:8000>. An empty database is seeded with seven demo items.
The **Demo** screen imports the fixtures again; **How it works** shows the data
flow, the core code, design trade-offs, failure modes and a possible AWS path.

At runtime the app makes no outbound requests with default settings.

## n8n workflow

```bash
docker compose --profile n8n up --build -d
docker compose exec n8n n8n import:workflow --input=/workflows/curiofeed-ingest.json
```

Open <http://localhost:5678>, create the local owner account, open
**CurioFeed - fixture feed ingest** and run it. Or run it from the terminal:

```bash
docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id=curiofeedIngest1
```

It fetches the RSS fixture from the app, maps it and posts it to `/api/ingest`.
With a seeded database every item is reported as a duplicate, which is the
expected result. To see items created, start the app with an empty volume and
`CURIOFEED_SEED=0` set in the `app` service.

Outside Compose, change the two `http://app:8000` URLs in the workflow.

## API

```bash
curl -s http://localhost:8000/api/ingest -H 'Content-Type: application/json' \
  -d '{"items":[{"url":"https://example.org/post","title":"A post","tags":["ideas"]}]}'
```

```bash
curl -s 'http://localhost:8000/api/items?q=post&tag=ideas'
```

`POST /api/ingest` accepts 1–100 items: `url` and `title` are required;
`summary`, `source`, `published_at` and `tags` are optional. Items are identified
by canonical URL (tracking parameters, fragment, default port and trailing slash
are ignored). Replays return `duplicate` and never modify the stored item.
An invalid item rejects the whole request with HTTP 422.

## Summaries

| `CURIOFEED_SUMMARIZER` | Behaviour |
| --- | --- |
| `off` (default) | No summaries |
| `demo` | First two sentences of the text, labelled as demo, not AI |
| `local` | Calls an Ollama-compatible server on this machine |

```bash
CURIOFEED_SUMMARIZER=demo docker compose up --build
```

For `local`, install the model yourself and set `CURIOFEED_LLM_URL` and
`CURIOFEED_LLM_MODEL` if the defaults (`llama3.2`, port 11434) do not apply.
Only loopback and `host.docker.internal` are accepted. From a container on Linux,
the model server must also listen on the Docker bridge interface.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Smoke test against a running instance (it adds one item titled "Smoke test item"):

```bash
python scripts/smoke.py
```

## Security notes

There is **no authentication**. Ports are published on `127.0.0.1` only; do not
expose them. Details and limits are on the How it works screen.

## Not in 0.1

Live feed fetching, user accounts, backups, database migrations, pagination
(lists show the newest 100 matches) and cloud deployment.

To reset all Compose data, including n8n:

```bash
docker compose --profile n8n down -v
```

## License

[MIT](LICENSE)
