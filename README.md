# chat-bot

Syncs OptiSigns help articles from YouTube & Other Video Platforms, Microsoft Apps,
and Google Apps to an OpenAI Vector Store. It indexes new or changed Markdown by
article ID and content hash. OpenAI uses 800-token chunks with 400-token overlap.
The sync report includes an estimated chunk count.

## Setup and run locally

Clone the repo, open a terminal in the repo root, and start Docker. Copy
`.env.sample` to `.env`. Set `OPENAI_API_KEY` and `VECTOR_STORE_ID`, and use a
File Search model in `OPENAI_MODEL`.

```sh
docker build -t knowledge-sync:local .
sh deploy/run-sync.sh sync --dry-run
sh deploy/run-sync.sh sync
docker run --rm --env-file .env knowledge-sync:local \
  ask "How do I add a YouTube video?"
```

The dry-run previews changes. The following `sync` command applies them and exits.
For the complete Docker commands for `fetch`, `scrape`, `upload`, `ask`, and tests,
see the [local Docker guide](docs/local-docker.md).

## Daily job logs

GitHub Actions runs **Daily Sync** at 03:17 ICT. In **Settings → Secrets and
variables → Actions**, set repository secrets `OPENAI_API_KEY` and `VECTOR_STORE_ID`.
Open [Daily Sync logs](https://github.com/luudatphat/chat-bot/actions/workflows/daily-sync.yml)
and select a run to see its terminal output and the `daily-sync-logs` artifact.
Use **Run workflow** with **dry_run** selected to preview a manual run.

## Sample answer

<a href="docs/screenshots/youtube-playground.png"><img src="docs/screenshots/youtube-playground.png" width="650" alt="Assistant answers how to add a YouTube video and cites the OptiSigns article URL."></a>
