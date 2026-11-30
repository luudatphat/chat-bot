from collections import Counter
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

import main
from src.config import Section
from src.services.markdown import render_article
from src.services.scraper import Article, ZendeskError
from src.services.sync import SyncResult, sync_articles
from src.services.vector_store import SOURCE, VectorStore, VectorStoreError

STORE_ID = "vs_test"
SECTION = Section(42, "Example Apps", "example-apps")


def article(article_id, body="<p>Current instructions.</p>"):
    return Article(
        id=article_id,
        section=SECTION,
        title=f"Example {article_id}",
        body=body,
        html_url=f"https://support.optisigns.com/hc/en-us/articles/{article_id}-Example",
        locale="en-us",
        created_at=None,
        updated_at="2026-11-30T08:00:00Z",
        edited_at=None,
    )


def attachment(source_article, file_id, *, status="completed", created_at=1):
    return SimpleNamespace(
        id=file_id,
        vector_store_id=STORE_ID,
        status=status,
        created_at=created_at,
        last_error=None,
        attributes={
            "source": SOURCE,
            "article_id": str(source_article.id),
            "section_id": str(source_article.section.id),
            "article_url": source_article.html_url,
            "content_hash": sha256(render_article(source_article).encode("utf-8")).hexdigest(),
        },
    )


@pytest.fixture
def api(monkeypatch):
    client = Mock()
    files = client.vector_stores.files
    state = {}
    events = []
    sources = []
    fail_indexing = set()
    fail_detachment = set()
    tokenizer = Mock(return_value=2)
    monkeypatch.setattr("src.services.sync.fetch_articles", lambda sections: list(sources))
    monkeypatch.setattr("src.services.sync.estimate_chunks", tokenizer)

    def upload(*, file, purpose):
        file_id = f"file-new-{client.files.create.call_count}"
        events.append(("upload", file_id))
        return SimpleNamespace(id=file_id)

    def attach(store_id, *, file_id, attributes, chunking_strategy):
        events.append(("attach", file_id))
        file = SimpleNamespace(
            id=file_id, vector_store_id=store_id, status="in_progress",
            created_at=2, last_error=None, attributes=attributes,
        )
        state[file_id] = file
        return file

    def poll(file_id, **kwargs):
        events.append(("poll", file_id))
        file = state[file_id]
        file.status = "failed" if file.attributes["article_id"] in fail_indexing else "completed"
        return file

    def detach(file_id, **kwargs):
        events.append(("detach", file_id))
        if file_id in fail_detachment:
            return SimpleNamespace(deleted=False)
        del state[file_id]
        return SimpleNamespace(deleted=True)

    client.files.create.side_effect = upload
    files.list.side_effect = lambda store_id: list(state.values())
    files.create.side_effect = attach
    files.poll.side_effect = poll
    files.delete.side_effect = detach
    return SimpleNamespace(
        client=client, store=VectorStore(client, STORE_ID), files=files, state=state,
        sources=sources, events=events, fail_indexing=fail_indexing,
        fail_detachment=fail_detachment, tokenizer=tokenizer,
    )


def test_sync_adds_updates_and_skips_then_becomes_a_no_op(api):
    previous = article(101, "<p>Old instructions.</p>")
    unchanged = article(103)
    missing = article(104)
    api.sources.extend([article(101), article(102), unchanged])
    api.state.update({
        "file-old": attachment(previous, "file-old"),
        "file-unchanged": attachment(unchanged, "file-unchanged"),
        "file-missing": attachment(missing, "file-missing"),
    })

    result = sync_articles(api.store, [SECTION], dry_run=False)

    assert result.total_articles == 3
    assert result.counts == Counter(added=1, updated=1, skipped=1)
    assert result.files_indexed == 2
    assert result.estimated_chunks_indexed == 4
    assert result.attachments_detached == 1
    assert result.cleanup_pending == result.failed == 0
    assert api.events == [
        ("upload", "file-new-1"), ("attach", "file-new-1"), ("poll", "file-new-1"),
        ("detach", "file-old"),
        ("upload", "file-new-2"), ("attach", "file-new-2"), ("poll", "file-new-2"),
    ]
    assert api.state["file-new-1"].attributes["updated_at"] == api.sources[0].updated_at
    assert "file-missing" in api.state
    api.client.files.delete.assert_not_called()
    api.client.responses.create.assert_not_called()

    api.events.clear()
    api.sources[2] = replace(unchanged, updated_at="2026-12-01T00:00:00Z")
    rerun = sync_articles(api.store, [SECTION], dry_run=False)

    assert rerun.counts == Counter(skipped=3)
    assert rerun.files_indexed == rerun.attachments_detached == rerun.failed == 0
    assert api.events == []


def test_failed_indexing_keeps_the_completed_previous_version(api):
    api.sources.extend([article(101), article(102)])
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")
    api.fail_indexing.add("101")

    result = sync_articles(api.store, [SECTION], dry_run=False)

    assert result.counts == Counter(added=1)
    assert result.failed == 1
    assert "returned failed" in result.errors[0]
    assert api.state["file-old"].status == "completed"
    assert api.state["file-new-1"].status == "failed"
    assert result.cleanup_pending == 1
    api.files.delete.assert_not_called()


def test_retry_cleans_failed_attachments_and_keeps_the_completed_version(api):
    api.sources.append(article(101))
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")
    api.fail_indexing.add("101")

    first = sync_articles(api.store, [SECTION], dry_run=False)
    assert first.failed == 1

    api.events.clear()
    second = sync_articles(api.store, [SECTION], dry_run=False)

    assert second.failed == 1
    assert second.attachments_detached == 1
    assert api.events[0] == ("detach", "file-new-1")
    assert set(api.state) == {"file-old", "file-new-2"}
    assert api.state["file-old"].status == "completed"
    assert api.state["file-new-2"].status == "failed"
    api.client.files.delete.assert_not_called()


def test_retry_reconciles_duplicates_after_a_cleanup_failure(api):
    api.sources.append(article(101))
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")
    api.fail_detachment.add("file-old")

    first = sync_articles(api.store, [SECTION], dry_run=False)

    assert first.failed == 1
    assert first.files_indexed == 1
    assert first.cleanup_pending == 1
    assert set(api.state) == {"file-old", "file-new-1"}

    api.fail_detachment.clear()
    api.events.clear()
    retry = sync_articles(api.store, [SECTION], dry_run=False)

    assert retry.counts == Counter(skipped=1)
    assert retry.files_indexed == retry.failed == retry.cleanup_pending == 0
    assert retry.attachments_detached == 1
    assert api.events == [("detach", "file-old")]
    assert set(api.state) == {"file-new-1"}


def test_sync_resumes_matching_in_progress_attachment(api):
    current = article(101)
    api.sources.append(current)
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")
    api.state["file-pending"] = attachment(
        current, "file-pending", status="in_progress", created_at=2
    )

    result = sync_articles(api.store, [SECTION], dry_run=False)

    assert result.counts == Counter(updated=1)
    assert result.files_indexed == 1
    assert api.events == [("poll", "file-pending"), ("detach", "file-old")]
    api.client.files.create.assert_not_called()


def test_dry_run_reads_both_sides_and_reports_changes_without_writes(api):
    api.sources.extend([article(101), article(102)])
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")

    result = sync_articles(api.store, [SECTION], dry_run=True)

    assert result.counts == Counter(added=1, updated=1)
    assert result.planned_changes == [
        "article_id=101 action=updated attachments_to_detach=1",
        "article_id=102 action=added attachments_to_detach=0",
    ]
    assert result.files_indexed == result.attachments_detached == result.failed == 0
    assert result.cleanup_pending == 1
    assert api.events == []
    api.tokenizer.assert_not_called()
    api.client.responses.create.assert_not_called()


def test_batch_is_validated_before_writes(api):
    api.sources.extend([article(101), replace(article(102), html_url="https://example.com")])

    with pytest.raises(ValueError, match="Invalid article URL"):
        sync_articles(api.store, [SECTION], dry_run=False)

    assert api.events == []


def test_failed_source_fetch_keeps_the_store_unchanged(api, monkeypatch):
    def fail_fetch(sections):
        raise ZendeskError("Zendesk unavailable")

    monkeypatch.setattr("src.services.sync.fetch_articles", fail_fetch)
    api.state["file-old"] = attachment(article(101, "<p>Old.</p>"), "file-old")

    with pytest.raises(ZendeskError, match="Zendesk unavailable"):
        sync_articles(api.store, [SECTION], dry_run=False)

    assert api.events == []


def test_sync_rejects_malformed_managed_metadata_before_writes(api):
    api.sources.append(article(101))
    file = attachment(article(101), "file-invalid")
    del file.attributes["content_hash"]
    api.state[file.id] = file

    with pytest.raises(VectorStoreError, match="Invalid metadata"):
        sync_articles(api.store, [SECTION], dry_run=False)

    assert api.events == []


@pytest.mark.parametrize(
    ("argv", "dry_run", "exit_code"),
    [([], False, 1), (["sync", "--dry-run"], True, 0)],
)
def test_sync_cli_default_and_dry_run(argv, dry_run, exit_code, capsys, monkeypatch, tmp_path):
    result = SyncResult(total_articles=1)
    if exit_code:
        result.errors.append("article_id=101 indexing failed")
    else:
        result.counts["skipped"] = 1
    run = Mock(return_value=result)
    monkeypatch.setattr(main, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main, "sync_articles", run)
    monkeypatch.setattr(main, "load_sections", lambda: [SECTION])
    monkeypatch.setattr(main, "load_environment", lambda: None)
    monkeypatch.setattr(main, "openai_client", MagicMock())
    monkeypatch.setenv("VECTOR_STORE_ID", STORE_ID)

    assert main.main(argv) == exit_code
    assert run.call_args.kwargs == {"dry_run": dry_run}
    output = capsys.readouterr()
    assert f"failed={exit_code}" in output.out
    assert "mode=dry-run" in output.out if dry_run else "mode=sync" in output.out
    assert bool(output.err) is bool(exit_code)
