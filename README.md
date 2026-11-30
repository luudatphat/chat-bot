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
