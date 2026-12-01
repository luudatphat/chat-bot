# chat-bot

Syncs OptiSigns help articles from YouTube & Other Video Platforms, Microsoft
Apps, and Google Apps into an OpenAI Vector Store. Each run compares Article IDs
and SHA-256 hashes, then indexes new or changed Markdown.

## Test locally with Docker

Open a terminal in the repository root, where `Dockerfile` is located.

### 1. Check Docker and build the image

```sh
docker info --format '{{.ServerVersion}}'
docker build -t knowledge-sync:local .
docker run --rm --network none knowledge-sync:local --help
```

The first command prints the Docker engine version. If it cannot connect,
start Docker Desktop or OrbStack, then try again. The last command should
list the CLI commands, including `sync`, `scrape`, and `ask`.

### 2. Run unit tests without API credentials

```sh
docker run --rm --network none --entrypoint python \
  --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" \
  knowledge-sync:local -m pytest -q -p no:cacheprovider
```

Expect `48 passed`. These tests use mocked APIs and the container has
network access disabled.

### 3. Preview sync against Zendesk and OpenAI

```sh
test -f .env || cp .env.sample .env
```

Set `OPENAI_API_KEY` and `VECTOR_STORE_ID` in `.env` as plain `NAME=value`
lines. If you need a store, leave its ID blank and run
`docker run --rm --env-file .env knowledge-sync:local setup-store`, then
save the printed ID in `.env`.

```sh
sh deploy/run-sync.sh sync --dry-run
tail -n 12 logs/daily-job.log
cat logs/sync-report.json
```

The runner mounts `logs/` on your machine. Look for `mode=dry-run` and
`status=success`. If the store already matches all 35 articles, you'll see
`added=0 updated=0 skipped=35 failed=0`. The preview reads both APIs and
reports planned changes without writing to the store.

### 4. Run a real sync after reviewing the preview

```sh
sh deploy/run-sync.sh
echo $?
```

The container applies changes and exits. Code `0` means success. Code `1`
means the job failed. Read `logs/daily-job.log` for details. To test a
failure without using an API, run `docker run --rm --network none
knowledge-sync:local` without an env file and check for exit code `1`.

## Schedule or move the job

On a Linux Docker host, clone the repo, build the image and run the dry-run
above. Replace the paths in [the cron example](deploy/knowledge-sync.cron.example)
and add the entry with `crontab -e` under a user who can run Docker. The example
runs at 03:17 in the host's timezone. The runner uses a fixed container name
to prevent overlap on that Docker host. Set `SYNC_IMAGE` to use a registry image.

A managed container scheduler can run the same image with its default
entrypoint and runtime settings. Build for the target CPU architecture or use
a multi-platform image. Configure one execution at a time, stop the old schedule
before moving, and view stdout in the provider's job logs. Mount a writable
`/app/logs` if the provider supports persistent files. The Vector Store holds
the sync state, so a host move does not require copying local Markdown or logs.

## Chatbot and Markdown

To inspect source IDs, run `docker run --rm knowledge-sync:local fetch`.
To export the Markdown to your machine:

```sh
mkdir -p articles
docker run --rm --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$PWD/articles,target=/app/articles" knowledge-sync:local scrape
```

Set `OPENAI_MODEL` in `.env` and run
`docker run --rm --env-file .env knowledge-sync:local ask "How do I add a YouTube video?"`
to check the chatbot.
See the [Playground screenshot](docs/screenshots/youtube-playground.png).

OpenAI's [automatic chunking](https://developers.openai.com/api/reference/resources/vector_stores/subresources/files/methods/create)
uses 800-token chunks with 400-token overlap. The report estimates chunk counts
using `cl100k_base`.
