# chat-bot

## Local setup

Python 3.11 or later is required. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --help
python -m pytest -q
```

`.env.sample` lists the settings reserved for the chatbot and vector store.

## Fetch the article list

`python main.py fetch` prints IDs and titles from the public English help center.
The fixed scope in `config/sections.json` covers YouTube & Other Video Platforms,
Microsoft Apps, and Google Apps. The command expects at least 30 unique articles,
including the required YouTube guide.

## Save the articles as Markdown

```sh
python main.py scrape
```

Files are generated locally at `articles/<section-slug>/<article-id>-<article-slug>.md`.
They contain the title, source URL, and converted article body. Relative links and
table-of-contents anchors remain as authored in the source. Each article keeps its
existing filename within the section if its title changes. Run `scrape` after
cloning to generate the files for review.

## Index the Markdown in OpenAI

Copy `.env.sample` to `.env` and set `OPENAI_API_KEY`. Run
`python main.py setup-store` and save the printed `VECTOR_STORE_ID` in `.env`.
Subsequent runs of `setup-store` verify the configured store.

```sh
python main.py upload --article-id 360051014713
python main.py upload
```

Use a store dedicated to these exports and run one upload at a time. Already
indexed files with matching article IDs and SHA-256 hashes are skipped. An
existing attachment with different Markdown bytes stops the import. If an
upload succeeds and attachment fails, the CLI reports the uploaded file ID for
inspection.

OpenAI's automatic chunking currently uses 800-token chunks with 400-token
overlap. The CLI estimates indexed chunks from the Markdown with the
`cl100k_base` tokenizer. The Vector Store API reports indexing status and usage
in bytes. See the [file indexing reference](https://developers.openai.com/api/reference/resources/vector_stores/subresources/files/methods/create).

## Ask the chatbot

Set `OPENAI_MODEL` in `.env` to a model with File Search access, such as
`gpt-6-luna`, which was used for the Playground demo.

```sh
python main.py ask "How do I add a YouTube video?"
```

The CLI searches the configured store and prints up to three verified
article URLs. The [Playground screenshot](docs/screenshots/youtube-playground.png)
shows the YouTube question, answer, and source URL.

## Sync changes from Zendesk

```sh
python main.py sync --dry-run
python main.py
```

Preview compares fresh Zendesk Markdown with the configured store. The default
command runs one sync and exits. It skips unchanged articles, and detaches old
versions only after the replacement indexes successfully. Failed attachments
are detached before a retry. The 30-article minimum applies to the initial
fetch and export. Sync leaves articles missing from the fetched sections in
the store. Run one sync at a time for each store.

Sync writes progress to the terminal and `logs/daily-job.log`. Its latest
result is saved in `logs/sync-report.json`, including the run mode, UTC
timestamps, article counts, and errors. If the source count is unavailable,
the report records `total_articles: null`. Standalone upload writes progress
to the terminal and `logs/upload.log`.
