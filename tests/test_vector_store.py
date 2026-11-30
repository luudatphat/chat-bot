from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.config import Section
from src.services.vector_store import (
    INDEX_TIMEOUT,
    MarkdownDocument,
    UploadResult,
    VectorStore,
    VectorStoreError,
    load_documents,
)

STORE_ID = "vs_test"
SECTION = Section(42, "Example Apps", "example-apps")
ARTICLE_URL = "https://support.optisigns.com/hc/en-us/articles/123-Example"


@pytest.fixture
def document():
    return MarkdownDocument(
        123,
        SECTION.id,
        ARTICLE_URL,
        "123-example.md",
        f"# Example\n\nArticle URL: {ARTICLE_URL}\n\nInstructions.\n".encode("utf-8"),
    )


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("src.services.vector_store.estimate_chunks", lambda content: 3)
    client = Mock()
    client.vector_stores.files.list.return_value = []
    client.files.create.return_value.id = "file-test"
    return client


def remote_file(document, status="completed", attributes=None):
    return SimpleNamespace(
        id="file-test",
        vector_store_id=STORE_ID,
        status=status,
        attributes=document.attributes() if attributes is None else attributes,
        last_error=None,
    )


def test_load_documents_selects_saved_markdown_by_article_id(tmp_path, document):
    section_dir = tmp_path / SECTION.slug
    section_dir.mkdir()
    (section_dir / document.filename).write_bytes(document.content)

    assert load_documents(tmp_path, [SECTION], 123) == [document]
    with pytest.raises(ValueError, match="No Markdown exports for article 456"):
        load_documents(tmp_path, [SECTION], 456)


def test_upload_attaches_exact_bytes_with_attributes_and_waits(client, document):
    files = client.vector_stores.files
    files.create.return_value = remote_file(document, status="in_progress")
    files.poll.return_value = remote_file(document)

    result = VectorStore(client, STORE_ID).upload_documents([document])

    client.files.create.assert_called_once_with(
        file=(document.filename, document.content, "text/markdown"),
        purpose="assistants",
    )
    files.create.assert_called_once_with(
        STORE_ID,
        file_id="file-test",
        attributes=document.attributes(),
        chunking_strategy={"type": "auto"},
    )
    files.poll.assert_called_once_with(
        "file-test", vector_store_id=STORE_ID, max_wait_seconds=INDEX_TIMEOUT
    )
    assert result == UploadResult(files_indexed=1, skipped=0, estimated_chunks_indexed=3)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("completed", UploadResult(0, 1, 0)),
        ("in_progress", UploadResult(1, 0, 3)),
    ],
)
def test_upload_reuses_matching_attachment(client, document, status, expected):
    files = client.vector_stores.files
    files.list.return_value = [remote_file(document, status=status)]
    files.poll.return_value = remote_file(document)

    assert VectorStore(client, STORE_ID).upload_documents([document]) == expected
    client.files.create.assert_not_called()
    files.create.assert_not_called()
    assert files.poll.call_count == (1 if status == "in_progress" else 0)


def test_upload_rejects_conflicting_content_before_writing(client, document):
    older = replace(document, content=b"Previous Markdown")
    client.vector_stores.files.list.return_value = [remote_file(older)]

    with pytest.raises(VectorStoreError, match="already has a different version"):
        VectorStore(client, STORE_ID).upload_documents([document])

    client.files.create.assert_not_called()


def test_upload_reads_entire_listing_before_writing(client, document):
    def paginated_files():
        yield remote_file(document, attributes={"source": "another-importer"})
        yield remote_file(document, attributes={"source": document.attributes()["source"]})

    client.vector_stores.files.list.return_value = paginated_files()

    with pytest.raises(VectorStoreError, match="Invalid metadata"):
        VectorStore(client, STORE_ID).upload_documents([document])

    client.files.create.assert_not_called()


def test_upload_reports_failed_indexing(client, document):
    files = client.vector_stores.files
    files.create.return_value = remote_file(document, status="in_progress")
    files.poll.return_value = remote_file(document, status="failed")

    with pytest.raises(VectorStoreError, match="Indexing file-test returned failed"):
        VectorStore(client, STORE_ID).upload_documents([document])

    files.delete.assert_not_called()
    client.files.delete.assert_not_called()


def test_detach_only_removes_managed_attachment(client, document):
    files = client.vector_stores.files
    files.delete.return_value.deleted = True
    store = VectorStore(client, STORE_ID)

    with pytest.raises(VectorStoreError, match="Refusing to detach unmanaged file"):
        store.detach_file(remote_file(document, attributes={}))

    store.detach_file(remote_file(document))
    files.delete.assert_called_once_with("file-test", vector_store_id=STORE_ID)
    client.files.delete.assert_not_called()
