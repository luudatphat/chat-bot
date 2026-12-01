# Local Docker guide

## Run locally with Docker

After cloning the repo, open a terminal in the directory that contains
`Dockerfile`. Start Docker Desktop or OrbStack. The commands below work with
Docker and use paths relative to this directory.

### 1. Build the image

```sh
docker info --format '{{.ServerVersion}}'
docker build -t knowledge-sync:local .
```

The image starts `python main.py`. Pass the CLI command after the image name.
Follow steps 2–6 to fetch, export, index and query the articles. If your Vector
Store is already indexed, configure `.env` in step 4 and go straight to step 6.

### 2. Fetch article IDs and titles

```sh
docker run --rm knowledge-sync:local fetch
```

`fetch` prints article IDs, section slugs and titles from OptiSigns.
`fetch` and `scrape` use the public help center and require only outbound
network access.

### 3. Save the articles as Markdown

```sh
mkdir -p articles
docker run --rm --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$PWD/articles,target=/app/articles" \
  knowledge-sync:local scrape
```

`scrape` fetches the articles and saves them under
`articles/<section-slug>/<article-id>-<article-slug>.md`. The bind mount keeps
the files on your computer after the container exits. The next container can
read them from that same folder.

### 4. Configure OpenAI

```sh
test -f .env || cp .env.sample .env
```

In `.env`, set `OPENAI_API_KEY` and `VECTOR_STORE_ID` as plain `NAME=value`
lines. `ask` also uses `OPENAI_MODEL`, which is set in `.env.sample`.

If you need a new store, set the API key, leave `VECTOR_STORE_ID` blank and
run the command below. Save the printed `VECTOR_STORE_ID=vs_...` in `.env`.
With an existing ID, the same command verifies the store.

```sh
docker run --rm --env-file .env knowledge-sync:local setup-store
```

### 5. Upload the Markdown to the Vector Store

```sh
mkdir -p logs
docker run --rm --user "$(id -u):$(id -g)" --env-file .env \
  --mount "type=bind,source=$PWD/articles,target=/app/articles,readonly" \
  --mount "type=bind,source=$PWD/logs,target=/app/logs" \
  knowledge-sync:local upload
```

This reads the Markdown from step 3 and indexes it. The terminal and
`logs/upload.log` show progress and a summary with `files_indexed`, `skipped`
and `estimated_chunks_indexed`. To upload only the YouTube guide first,
replace `upload` on the last line with `upload --article-id 360051014713`.
Uploading the full set later skips matching files already indexed. Use `sync`
to update articles whose content has changed in a previously indexed store.

### 6. Ask the chatbot

```sh
docker run --rm --env-file .env knowledge-sync:local \
  ask "How do I add a YouTube video?"
```

The CLI reads the indexed Vector Store and prints the answer with verified
article URLs. For the example question, check for the OptiSigns YouTube guide.
The `articles/` mount is only needed for exporting and uploading Markdown.
See the [Playground screenshot](screenshots/youtube-playground.png).

To supply values directly, replace the placeholders in the `-e` arguments below.
`upload` and `sync` use the same `OPENAI_API_KEY` and `VECTOR_STORE_ID` variables.

```sh
docker run --rm \
  -e OPENAI_API_KEY=OPENAI_API_KEY \
  -e 'VECTOR_STORE_ID=VECTOR_STORE_ID_key' \
  -e OPENAI_MODEL=gpt-6-luna \
  knowledge-sync:local ask "How do I add a YouTube video?"
```

## Check the Docker image and run tests

```sh
docker run --rm --network none knowledge-sync:local --help

docker run --rm --network none --entrypoint python \
  --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" \
  knowledge-sync:local -m pytest -q -p no:cacheprovider
```

The first command lists the available CLI commands. The test suite uses mocked
APIs and runs without credentials or network access.

## Run the daily sync locally

`sync` pulls fresh content from OptiSigns and compares it with the configured
Vector Store. It fetches and converts articles inside the job, so you can run
it after building the image and setting `.env`.

### Preview changes

```sh
sh deploy/run-sync.sh sync --dry-run
tail -n 12 logs/daily-job.log
cat logs/sync-report.json
```

The runner mounts `logs/` on your machine. Look for `mode=dry-run` and
`status=success`. If the store already matches all 35 articles, you'll see
`added=0 updated=0 skipped=35 failed=0`. The preview reads both APIs and
reports planned changes without writing to the store.

### Apply the changes

```sh
sh deploy/run-sync.sh
echo $?
```

The container applies changes and exits. Code `0` means success. Code `1`
means the job failed. Read `logs/daily-job.log` for details. To test a
failure without using an API, run `docker run --rm --network none
knowledge-sync:local` without an env file and check for exit code `1`.

## Schedule or move the job

For GitHub Actions setup and the daily log link, see the [README](../README.md#daily-job-logs).

On a Linux Docker host, clone the repo, build the image and run the dry-run
above. Replace the paths in [the cron example](../deploy/knowledge-sync.cron.example)
and add the entry with `crontab -e` under a user who can run Docker. The example
runs at 03:17 in the host's timezone. The runner uses a fixed container name
to prevent overlap on that Docker host. Set `SYNC_IMAGE` to use a registry image.

A managed container scheduler can run the same image with its default
entrypoint and runtime settings. Build for the target CPU architecture or use
a multi-platform image. Configure one execution at a time, stop the old schedule
before moving, and view stdout in the provider's job logs. Mount a writable
`/app/logs` if the provider supports persistent files. The Vector Store holds
the sync state, so a host move does not require copying local Markdown or logs.

The sync report estimates chunk counts using `cl100k_base` and OpenAI's
default 800-token chunks with 400-token overlap.
[OpenAI file indexing reference](https://developers.openai.com/api/reference/resources/vector_stores/subresources/files/methods/create)
