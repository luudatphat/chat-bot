"""Command-line entry point for the knowledge base tooling."""

import argparse

from src.config import load_environment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Knowledge base tooling")
    parser.parse_args(argv)
    load_environment()
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
