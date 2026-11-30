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
