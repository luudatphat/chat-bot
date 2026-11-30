"""Upload Markdown documents and track OpenAI Vector Store indexing."""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

import tiktoken
from openai import APIError, APIStatusError, OpenAI
from openai.types.vector_stores import VectorStoreFile

from src.config import Section
from src.utils.logger import LOGGER

SOURCE = "optisigns-zendesk"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 400
INDEX_TIMEOUT = 120


class VectorStoreError(RuntimeError):
    """The store operation could not complete safely."""


@dataclass(frozen=True)
class MarkdownDocument:
    article_id: int
    section_id: int
    article_url: str
    filename: str
    content: bytes
    updated_at: str | None = None

    def __post_init__(self) -> None:
        url = urlsplit(self.article_url)
        if (
            url.scheme != "https"
            or url.netloc != "support.optisigns.com"
            or not re.match(rf"/hc/en-us/articles/{self.article_id}(?:-|/|$)", url.path)
            or len(self.article_url) > 512
        ):
            raise ValueError(f"Invalid article URL for article {self.article_id}")
        if self.updated_at is not None and (
            not isinstance(self.updated_at, str) or len(self.updated_at) > 512
        ):
            raise ValueError(f"Invalid updated_at for article {self.article_id}")

    def attributes(self) -> dict[str, str]:
        attributes = {
            "source": SOURCE,
            "article_id": str(self.article_id),
            "section_id": str(self.section_id),
            "article_url": self.article_url,
            "content_hash": sha256(self.content).hexdigest(),
        }
        if self.updated_at:
            attributes["updated_at"] = self.updated_at
        return attributes

    def matches_version(self, stored: Mapping[str, str | float | bool] | None) -> bool:
        """Compare content and stable metadata across all import versions."""
        attributes = stored or {}
        return all(
            attributes.get(key) == value
            for key, value in self.attributes().items()
            if key != "updated_at"
        )


@dataclass(frozen=True)
class UploadResult:
    files_indexed: int
    skipped: int
    estimated_chunks_indexed: int


def load_documents(
    output_dir: Path, sections: Sequence[Section], article_id: int | None = None
) -> list[MarkdownDocument]:
    """Read the requested Markdown exports from the configured sections."""
    documents: dict[int, MarkdownDocument] = {}
    pattern = "*.md" if article_id is None else f"{article_id}-*.md"
    for section in sections:
        for path in sorted((output_dir / section.slug).glob(pattern)):
            match = re.fullmatch(r"([1-9][0-9]*)-[a-z0-9-]+\.md", path.name)
            if match is None:
                raise ValueError(f"Unexpected Markdown filename: {path}")
            document_id = int(match[1])
            if document_id in documents:
                raise ValueError(f"Multiple Markdown exports for article {document_id}")
            content = path.read_bytes()
            lines = content.decode("utf-8").splitlines()
            if len(lines) < 5 or not lines[0].startswith("# ") or not lines[2].startswith("Article URL: "):
                raise ValueError(f"Markdown export is missing its title or Article URL: {path}")
            article_url = lines[2].removeprefix("Article URL: ").strip()
            if not any(line.strip() for line in lines[4:]):
                raise ValueError(f"Empty Markdown body: {path}")
            documents[document_id] = MarkdownDocument(
                document_id, section.id, article_url, path.name, content
            )
    if not documents:
        selection = "the configured sections" if article_id is None else f"article {article_id}"
        raise ValueError(f"No Markdown exports for {selection}. Run 'scrape' first.")
    return list(documents.values())


def describe_api_error(error: APIError) -> str:
    if isinstance(error, APIStatusError):
        request_id = f", request ID {error.request_id}" if error.request_id else ""
        return f"HTTP {error.status_code}{request_id}"
    return type(error).__name__


def estimate_chunks(content: bytes) -> int:
    tokens = tiktoken.get_encoding("cl100k_base").encode_ordinary(content.decode("utf-8"))
    step = CHUNK_SIZE - CHUNK_OVERLAP
    return 1 + max(0, (len(tokens) - CHUNK_SIZE + step - 1) // step)


class VectorStore:
    def __init__(self, client: OpenAI, store_id: str) -> None:
        self.client = client
        self.store_id = store_id

    def iter_managed_files(self) -> Iterator[tuple[str, VectorStoreFile]]:
        """Read all pages and validate the metadata for application files."""
        # Iterating an SDK cursor page follows all subsequent pages.
        for file in self.client.vector_stores.files.list(self.store_id):
            attributes = file.attributes
            if attributes is None:
                continue
            if not isinstance(attributes, dict):
                raise VectorStoreError(f"Invalid metadata on Vector Store file {file.id}")
            if attributes.get("source") != SOURCE:
                continue
            article_id = attributes.get("article_id")
            section_id = attributes.get("section_id")
            digest = attributes.get("content_hash")
            article_url = attributes.get("article_url")
            if (
                not isinstance(article_id, str) or not re.fullmatch(r"[1-9][0-9]*", article_id)
                or not isinstance(section_id, str) or not re.fullmatch(r"[1-9][0-9]*", section_id)
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or not isinstance(article_url, str) or not article_url
                or file.vector_store_id != self.store_id
            ):
                raise VectorStoreError(f"Invalid metadata on managed Vector Store file {file.id}")
            yield article_id, file

    def list_managed_files(self) -> dict[str, VectorStoreFile]:
        """Read a store that is expected to contain one attachment per article."""
        result: dict[str, VectorStoreFile] = {}
        for article_id, file in self.iter_managed_files():
            if article_id in result:
                raise VectorStoreError(f"Multiple managed Vector Store files for article {article_id}")
            result[article_id] = file
        return result

    def _attach_document(self, document: MarkdownDocument) -> VectorStoreFile:
        LOGGER.info("article_id=%s uploading Markdown to OpenAI", document.article_id)
        uploaded = self.client.files.create(
            file=(document.filename, document.content, "text/markdown"),
            purpose="assistants",
        )
        LOGGER.info("article_id=%s attaching uploaded file %s", document.article_id, uploaded.id)
        try:
            return self.client.vector_stores.files.create(
                self.store_id,
                file_id=uploaded.id,
                attributes=document.attributes(),
                chunking_strategy={"type": "auto"},
            )
        except APIError as exc:
            raise VectorStoreError(
                f"Could not confirm attachment of OpenAI file {uploaded.id} for "
                f"article {document.article_id} ({describe_api_error(exc)})"
            ) from exc

    def index_document(
        self, document: MarkdownDocument, attachment: VectorStoreFile | None = None
    ) -> VectorStoreFile:
        """Attach a document or resume an existing attachment, then confirm indexing."""
        file = attachment if attachment is not None else self._attach_document(document)
        if file.status == "in_progress":
            LOGGER.info("article_id=%s waiting for indexing file=%s", document.article_id, file.id)
            file = self.client.vector_stores.files.poll(
                file.id, vector_store_id=self.store_id, max_wait_seconds=INDEX_TIMEOUT
            )
        if file.status != "completed":
            detail = f" ({file.last_error.code})" if file.last_error else ""
            raise VectorStoreError(f"Indexing {file.id} returned {file.status}{detail}")
        LOGGER.info("article_id=%s indexing completed file=%s", document.article_id, file.id)
        return file

    def upload_documents(self, documents: Sequence[MarkdownDocument]) -> UploadResult:
        """Index new documents and resume matching attachments from an interrupted run."""
        LOGGER.info("Reading existing Vector Store attachments")
        existing = self.list_managed_files()
        pending: list[tuple[MarkdownDocument, VectorStoreFile | None, int]] = []
        skipped = 0
        for document in documents:
            match = existing.get(str(document.article_id))
            if match is not None:
                if not document.matches_version(match.attributes):
                    raise VectorStoreError(
                        f"Article {document.article_id} already has a different version in the store"
                    )
                if match.status == "completed":
                    skipped += 1
                    LOGGER.info("article_id=%s skipped; matching file indexed", document.article_id)
                    continue
                if match.status != "in_progress":
                    raise VectorStoreError(
                        f"Article {document.article_id} has attachment {match.id} in status {match.status}"
                    )
            pending.append((document, match, estimate_chunks(document.content)))

        for document, match, _ in pending:
            try:
                self.index_document(document, match)
            except (APIError, OSError, VectorStoreError):
                LOGGER.error("article_id=%s upload or indexing failed", document.article_id)
                raise

        return UploadResult(
            files_indexed=len(pending),
            skipped=skipped,
            estimated_chunks_indexed=sum(chunks for _, _, chunks in pending),
        )

    def detach_file(self, file: VectorStoreFile) -> None:
        """Remove a managed attachment while preserving its underlying OpenAI file."""
        attributes = file.attributes or {}
        if file.vector_store_id != self.store_id or attributes.get("source") != SOURCE:
            raise VectorStoreError(f"Refusing to detach unmanaged file {file.id}")
        article_id = attributes.get("article_id", "unknown")
        LOGGER.info("article_id=%s detaching old file=%s", article_id, file.id)
        result = self.client.vector_stores.files.delete(file.id, vector_store_id=self.store_id)
        if not result.deleted:
            raise VectorStoreError(f"OpenAI did not confirm detachment of {file.id}")
        LOGGER.info("article_id=%s detached old file=%s", article_id, file.id)
