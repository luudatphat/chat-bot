"""Command-line entry point for the knowledge base tooling."""

import argparse
import os
import sys

from openai import APIError, OpenAI

from src.config import PROJECT_ROOT, load_environment, load_sections, require_env
from src.services.chatbot import ChatbotError, ask_chatbot
from src.services.markdown import save_articles
from src.services.scraper import ZendeskError, fetch_articles
from src.services.sync import SyncResult, sync_articles
from src.services.vector_store import (
    VectorStore,
    VectorStoreError,
    describe_api_error,
    load_documents,
)
from src.utils.logger import LOGGER, job_logging, safe_message, utc_timestamp, write_report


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


def job_error(error: Exception) -> str:
    detail = describe_api_error(error) if isinstance(error, APIError) else str(error)
    return safe_message(detail or type(error).__name__)


def run_upload(args: argparse.Namespace) -> int:
    with job_logging(PROJECT_ROOT / "logs" / "upload.log"):
        LOGGER.info("Upload started")
        try:
            load_environment()
            store_id = require_env("VECTOR_STORE_ID")
            if args.article_id is not None and args.article_id <= 0:
                raise ValueError("--article-id must be a positive integer")
            documents = load_documents(PROJECT_ROOT / "articles", load_sections(), args.article_id)
            LOGGER.info("Loaded %s Markdown files", len(documents))
            with openai_client() as client:
                result = VectorStore(client, store_id).upload_documents(documents)
        except Exception as exc:
            LOGGER.error("Upload failed: %s", job_error(exc))
            return 1

        LOGGER.info(
            "files_indexed=%s skipped=%s estimated_chunks_indexed=%s",
            result.files_indexed, result.skipped, result.estimated_chunks_indexed,
        )
        return 0


def run_ask(args: argparse.Namespace) -> None:
    model = require_env("OPENAI_MODEL")
    store_id = require_env("VECTOR_STORE_ID")
    with openai_client() as client:
        answer = ask_chatbot(client, model, store_id, args.question)
    print(answer)


def run_sync(args: argparse.Namespace) -> int:
    started_at = utc_timestamp()
    mode = "dry-run" if args.dry_run else "sync"
    logs_dir = PROJECT_ROOT / "logs"
    with job_logging(logs_dir / "daily-job.log"):
        LOGGER.info("Sync started mode=%s", mode)
        result = SyncResult(total_articles=None)
        run_error = None
        try:
            load_environment()
            store_id = require_env("VECTOR_STORE_ID")
            sections = load_sections()
            with openai_client() as client:
                result = sync_articles(VectorStore(client, store_id), sections, dry_run=args.dry_run)
        except Exception as exc:
            run_error = job_error(exc)
            LOGGER.error("Sync aborted: %s", run_error)

        for change in result.planned_changes:
            LOGGER.info("Would sync %s", change)
        if result.failed:
            LOGGER.error("Sync finished with %s failed articles", result.failed)

        status = "failed" if run_error is not None or result.failed else "success"
        metrics = result.metrics()
        errors = [run_error] if run_error is not None else [safe_message(error) for error in result.errors]
        report = {
            "started_at": started_at,
            "finished_at": utc_timestamp(),
            "mode": mode,
            "status": status,
            **metrics,
            "errors": errors,
            "planned_changes": result.planned_changes,
        }
        try:
            write_report(logs_dir / "sync-report.json", report)
        except OSError as exc:
            LOGGER.error("Could not write sync report: %s", job_error(exc))
            return 1

        summary = " ".join(f"{name}={value}" for name, value in metrics.items())
        LOGGER.info("mode=%s %s status=%s", mode, summary, status)
        return int(status == "failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Knowledge base tooling. The default command runs a one-shot sync."
    )
    commands = parser.add_subparsers(dest="command")
    parser.set_defaults(command="sync", handler=run_sync, dry_run=False)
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
    sync_parser = commands.add_parser("sync", help="synchronize Zendesk changes with the store")
    sync_parser.add_argument("--dry-run", action="store_true", help="preview changes without writing")
    sync_parser.set_defaults(handler=run_sync)
    args = parser.parse_args(argv)

    try:
        if args.command not in {"sync", "upload"}:
            load_environment()
        return args.handler(args) or 0
    except APIError as exc:
        print(f"{args.command}: OpenAI API request failed ({describe_api_error(exc)})", file=sys.stderr)
        return 1
    except (OSError, ValueError, ZendeskError, VectorStoreError, ChatbotError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
