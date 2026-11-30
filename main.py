"""Command-line entry point for the knowledge base tooling."""

import argparse
import sys

from src.config import PROJECT_ROOT, load_environment, load_sections
from src.services.markdown import save_articles
from src.services.scraper import ZendeskError, fetch_articles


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knowledge base tooling")
    commands = parser.add_subparsers(dest="command")
    fetch_parser = commands.add_parser("fetch", help="list articles in the configured Zendesk scope")
    fetch_parser.set_defaults(handler=run_fetch)
    scrape_parser = commands.add_parser("scrape", help="save articles as Markdown")
    scrape_parser.set_defaults(handler=run_scrape)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0

    load_environment()
    try:
        args.handler(args)
    except (OSError, ValueError, ZendeskError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
