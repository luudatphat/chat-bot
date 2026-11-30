"""Synchronize changed Zendesk articles with the configured OpenAI store."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from openai import APIError
from openai.types.vector_stores import VectorStoreFile

from src.config import Section
from src.services.markdown import article_filename, render_article
from src.services.scraper import fetch_articles
from src.services.vector_store import (
    MarkdownDocument,
    VectorStore,
    VectorStoreError,
    describe_api_error,
    estimate_chunks,
)
from src.utils.logger import LOGGER, safe_message, utc_timestamp

Action = Literal["added", "updated", "skipped"]
FAILED_INDEX_STATES = {"failed", "cancelled"}


@dataclass(frozen=True)
class SyncChange:
    document: MarkdownDocument
    action: Action
    matching_file: VectorStoreFile | None
    obsolete_files: list[VectorStoreFile]


@dataclass
class SyncResult:
    total_articles: int | None
    counts: Counter[Action] = field(default_factory=Counter)
    files_indexed: int = 0
    estimated_chunks_indexed: int = 0
    attachments_detached: int = 0
    cleanup_pending: int = 0
    errors: list[str] = field(default_factory=list)
    planned_changes: list[str] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return len(self.errors)

    def metrics(self) -> dict[str, int | None]:
        return {
            "total_articles": self.total_articles,
            "added": self.counts["added"],
            "updated": self.counts["updated"],
            "skipped": self.counts["skipped"],
            "failed": self.failed,
            "files_indexed": self.files_indexed,
            "estimated_chunks_indexed": self.estimated_chunks_indexed,
            "attachments_detached": self.attachments_detached,
            "cleanup_pending": self.cleanup_pending,
        }

    def report(self, *, mode: str, started_at: str, run_error: str | None) -> dict[str, object]:
        errors = [safe_message(error) for error in self.errors]
        if run_error is not None:
            errors.append(safe_message(run_error))
        return {
            "started_at": started_at,
            "finished_at": utc_timestamp(),
            "mode": mode,
            "status": "failed" if errors else "success",
            **self.metrics(),
            "errors": errors,
            "planned_changes": self.planned_changes,
        }


def _plan_change(
    document: MarkdownDocument, existing: Sequence[VectorStoreFile]
) -> SyncChange:
    completed = [file for file in existing if file.status == "completed"]
    matches = [file for file in existing if document.matches_version(file.attributes)]
    # Prefer an indexed copy. Resume an in-progress copy if available.
    ready = max(
        (file for file in matches if file.status == "completed"),
        key=lambda file: (file.created_at, file.id),
        default=None,
    )
    action: Action
    if ready is not None:
        matching_file = ready
        action = "skipped"
    else:
        matching_file = max(
            (file for file in matches if file.status == "in_progress"),
            key=lambda file: (file.created_at, file.id),
            default=None,
        )
        action = "updated" if completed else "added"

    obsolete = [file for file in existing if matching_file is None or file.id != matching_file.id]
    return SyncChange(document, action, matching_file, obsolete)


def _detach_files(
    store: VectorStore, files: Sequence[VectorStoreFile], result: SyncResult
) -> None:
    for file in files:
        store.detach_file(file)
        result.attachments_detached += 1
        result.cleanup_pending -= 1


def _apply_change(store: VectorStore, change: SyncChange, result: SyncResult) -> None:
    LOGGER.info("article_id=%s action=%s", change.document.article_id, change.action)
    failed_files = []
    remaining_files = []
    for file in change.obsolete_files:
        if file.status in FAILED_INDEX_STATES:
            failed_files.append(file)
        else:
            remaining_files.append(file)

    # Failed attachments do not serve content and can be removed before retrying.
    _detach_files(store, failed_files, result)
    if change.action != "skipped":
        chunks = estimate_chunks(change.document.content)
        store.index_document(change.document, change.matching_file)
        result.files_indexed += 1
        result.estimated_chunks_indexed += chunks

    # A matching completed copy is available before removing older versions.
    _detach_files(store, remaining_files, result)


def sync_articles(store: VectorStore, sections: Sequence[Section], *, dry_run: bool) -> SyncResult:
    """Read and validate both sides before making changes to any attachment."""
    LOGGER.info("Reading managed Vector Store attachments")
    existing = defaultdict(list)
    for article_id, file in store.iter_managed_files():
        existing[article_id].append(file)

    LOGGER.info("Fetching Zendesk articles from %s sections", len(sections))
    articles = fetch_articles(sections)
    LOGGER.info("Rendering and comparing %s Zendesk articles", len(articles))
    documents = [
        MarkdownDocument(
            article_id=article.id,
            section_id=article.section.id,
            article_url=article.html_url,
            filename=article_filename(article),
            content=render_article(article).encode("utf-8"),
            updated_at=article.updated_at,
        )
        for article in articles
    ]
    changes = [_plan_change(doc, existing.get(str(doc.article_id), [])) for doc in documents]
    result = SyncResult(
        total_articles=len(changes),
        cleanup_pending=sum(len(change.obsolete_files) for change in changes),
    )

    for change in changes:
        if dry_run:
            result.counts[change.action] += 1
            if change.action != "skipped" or change.obsolete_files:
                result.planned_changes.append(
                    f"article_id={change.document.article_id} action={change.action} "
                    f"attachments_to_detach={len(change.obsolete_files)}"
                )
            continue

        try:
            _apply_change(store, change, result)
        except (APIError, OSError, ValueError, VectorStoreError) as exc:
            detail = describe_api_error(exc) if isinstance(exc, APIError) else str(exc)
            message = safe_message(f"article_id={change.document.article_id} {detail}")
            LOGGER.error("%s", message)
            result.errors.append(message)
        else:
            result.counts[change.action] += 1

    return result
