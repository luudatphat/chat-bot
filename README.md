# Chat-bot-OpenAI

Syncs help center articles from the YouTube & Other Video Platforms, Microsoft Apps,
and Google Apps sections to an OpenAI Vector Store. It indexes new or changed
Markdown by article ID and content hash. OpenAI uses 800-token chunks with 400-token overlap.
The sync report includes an estimated chunk count.

## Setup

### Prerequisites

- **Git** — Install Git, clone this repository, and open a terminal in the folder containing `Dockerfile`. [Install Git](https://git-scm.com/install/)
- **Docker** — Install and start Docker. [Install Docker](https://docs.docker.com/get-docker/)
- **Python 3.13.18** — Included in the Docker image. To run the CLI directly on your machine, follow the [Python installation guide](https://docs.python.org/3.13/using/index.html).

### OpenAI

- **`OPENAI_API_KEY`** — Create a secret key in your OpenAI project. [Create an API key](https://platform.openai.com/api-keys)
- **`VECTOR_STORE_ID`** — Open a Vector Store in the same project and copy its `vs_...` ID. To create a store, see step 3 below. [Open Vector Stores](https://platform.openai.com/storage/vector_stores)

### Local configuration (optional)

1. On a fresh clone, copy the sample to `.env`.

   ```sh
   cp .env.sample .env
   ```

2. Open `.env` and fill in your key and Vector Store ID. `OPENAI_MODEL` is used by `ask`.

   ```dotenv
   OPENAI_API_KEY=your_openai_api_key
   VECTOR_STORE_ID=vs_your_vector_store_id
   OPENAI_MODEL=gpt-6-luna
   ```

## How to run locally

Run the commands from the repository root. If you configured `.env`, you can
build the image and preview the sync with these two commands.

```sh
docker build -t knowledge-sync:local .
sh deploy/run-sync.sh sync --dry-run
```

<details open>
<summary>Show the five Docker steps</summary>

The commands below pass OpenAI settings directly with `-e`. Replace the value
after `OPENAI_API_KEY=` with your API key and `VECTOR_STORE_ID_key` with your
Vector Store ID.

If you filled in `.env`, replace the two `-e` options for `OPENAI_API_KEY` and
`VECTOR_STORE_ID` with `--env-file .env` before the image name. For `ask`, you
can also load `OPENAI_MODEL` from the file.

### 1. Build and test the Docker image

```sh
docker build -t knowledge-sync:local .
docker run --rm --network none knowledge-sync:local --help

docker run --rm --network none --entrypoint python \
  --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" \
  knowledge-sync:local -m pytest -q -p no:cacheprovider
```

### 2. Fetch articles and save them as Markdown

```sh
docker run --rm knowledge-sync:local fetch

mkdir -p articles logs

docker run --rm --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$PWD/articles,target=/app/articles" \
  knowledge-sync:local scrape
```

`mkdir` creates `articles/` and `logs/` in your local clone. The bind mount
keeps the exported Markdown on your machine after the container exits.

### 3. Upload Markdown to the Vector Store

If you need a Vector Store, create it once before uploading. Use the printed
`vs_...` value as your `VECTOR_STORE_ID`.

```sh
docker run --rm -e OPENAI_API_KEY=OPENAI_API_KEY knowledge-sync:local setup-store
```

```sh
docker run --rm --user "$(id -u):$(id -g)" \
  -e OPENAI_API_KEY=OPENAI_API_KEY \
  -e VECTOR_STORE_ID=VECTOR_STORE_ID_key \
  --mount "type=bind,source=$PWD/articles,target=/app/articles,readonly" \
  --mount "type=bind,source=$PWD/logs,target=/app/logs" \
  knowledge-sync:local upload
```

Use `upload` to index Markdown for the first time. If the store contains an
older version of an article, use `sync` in step 5 to update it.

### 4. Ask the chatbot

If your Vector Store already contains the indexed YouTube guide, you can run
this command after building the image.

```sh
docker run --rm \
  -e OPENAI_API_KEY=OPENAI_API_KEY \
  -e VECTOR_STORE_ID=VECTOR_STORE_ID_key \
  -e OPENAI_MODEL=gpt-6-luna \
  knowledge-sync:local ask "How do I add a YouTube video?"
```

### 5. Preview and apply article updates

**Preview changes**

```sh
mkdir -p logs

docker run --rm --user "$(id -u):$(id -g)" \
  -e OPENAI_API_KEY=OPENAI_API_KEY \
  -e VECTOR_STORE_ID=VECTOR_STORE_ID_key \
  --mount "type=bind,source=$PWD/logs,target=/app/logs" \
  knowledge-sync:local sync --dry-run

cat logs/sync-report.json
```

**Apply changes after reviewing the report**

```sh
docker run --rm --user "$(id -u):$(id -g)" \
  -e OPENAI_API_KEY=OPENAI_API_KEY \
  -e VECTOR_STORE_ID=VECTOR_STORE_ID_key \
  --mount "type=bind,source=$PWD/logs,target=/app/logs" \
  knowledge-sync:local sync
```

</details>

## Link to daily job logs

Link : <a href="https://github.com/luudatphat/chat-bot/actions/workflows/daily-sync.yml">Daily job logs</a>

1. Choose a run from the **Daily Sync** workflow.

   <a href="docs/screenshots/daily-job-01.png"><img src="docs/screenshots/daily-job-01.png" width="650" alt="Daily Sync workflow showing where to select a run."></a>

2. In **Summary → Artifacts**, download `daily-sync-logs`. The archive contains `daily-job.log` and `sync-report.json`.

   <a href="docs/screenshots/daily-job-02.png"><img src="docs/screenshots/daily-job-02.png" width="650" alt="Daily Sync run summary showing the download button for the daily-sync-logs artifact."></a>

## Screenshot of assistant answering a sample question

<a href="docs/screenshots/youtube-playground.png"><img src="docs/screenshots/youtube-playground.png" width="650" alt="Assistant answers how to add a YouTube video and cites the OptiSigns article URL."></a>
