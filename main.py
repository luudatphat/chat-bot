"""Command-line entry point for the knowledge base tooling."""

import argparse
import os
import sys

from openai import APIError, OpenAI

from src.config import PROJECT_ROOT, load_environment, load_sections, require_env
from src.services.chatbot import ChatbotError, ask_chatbot
from src.services.markdown import save_articles
from src.services.scraper import ZendeskError, fetch_articles
from src.services.vector_store import (
    VectorStore,
    VectorStoreError,
    describe_api_error,
    load_documents,
)


def run_fetch(args: argparse.Namespace) -> None:
    articles = fetch_articles(load_sections())
    print(f"Fetched {len(articles)} unique articles.")
    for article in articles:
        print(f"{article.id}\t{article.section.slug}\t{article.title}")


def run_scrape(args: argparse.Namespace) -> None:
    output_dir = PROJECT_ROOT / "articles"
    articles = fetch_articles(load_sections())
    paths = save_articles(articles, output_dir)
    print(f"Saved {len(paths)} Markdown files under {output_dir}.")


def openai_client() -> OpenAI:
    # Retrying an ambiguous write could create another remote file.
    return OpenAI(api_key=require_env("OPENAI_API_KEY"), timeout=30.0, max_retries=0)


def run_setup_store(args: argparse.Namespace) -> None:
    store_id = os.getenv("VECTOR_STORE_ID", "").strip()
    with openai_client() as client:
        store = (
            client.vector_stores.retrieve(store_id) if store_id
            else client.vector_stores.create(name="OptiSigns Help Center")
        )
    if store.status == "expired":
        raise VectorStoreError(f"Vector Store {store.id} has expired")
    print(f"VECTOR_STORE_ID={store.id}")


def run_upload(args: argparse.Namespace) -> None:
    store_id = require_env("VECTOR_STORE_ID")
    if args.article_id is not None and args.article_id <= 0:
        raise ValueError("--article-id must be a positive integer")
    documents = load_documents(PROJECT_ROOT / "articles", load_sections(), args.article_id)
    with openai_client() as client:
        result = VectorStore(client, store_id).upload_documents(documents)
    print(
        f"files_indexed={result.files_indexed} skipped={result.skipped} "
        f"estimated_chunks_indexed={result.estimated_chunks_indexed}"
    )


def run_ask(args: argparse.Namespace) -> None:
    model = require_env("OPENAI_MODEL")
    store_id = require_env("VECTOR_STORE_ID")
    with openai_client() as client:
        answer = ask_chatbot(client, model, store_id, args.question)
    print(answer)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knowledge base tooling")
    commands = parser.add_subparsers(dest="command")
    fetch_parser = commands.add_parser("fetch", help="list articles in the configured Zendesk scope")
    fetch_parser.set_defaults(handler=run_fetch)
    scrape_parser = commands.add_parser("scrape", help="save articles as Markdown")
    scrape_parser.set_defaults(handler=run_scrape)
    setup_parser = commands.add_parser("setup-store", help="create or verify the OpenAI Vector Store")
    setup_parser.set_defaults(handler=run_setup_store)
    upload_parser = commands.add_parser("upload", help="index saved Markdown files in the Vector Store")
    upload_parser.add_argument("--article-id", type=int, help="upload one article by its Zendesk ID")
    upload_parser.set_defaults(handler=run_upload)
    ask_parser = commands.add_parser("ask", help="answer a question using indexed support articles")
    ask_parser.add_argument("question", help="support question to answer")
    ask_parser.set_defaults(handler=run_ask)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0

    load_environment()
    try:
        args.handler(args)
    except APIError as exc:
        print(f"{args.command}: OpenAI API request failed ({describe_api_error(exc)})", file=sys.stderr)
        return 1
    except (OSError, ValueError, ZendeskError, VectorStoreError, ChatbotError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
