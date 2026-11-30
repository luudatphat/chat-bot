import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import main
from src.config import Section
from src.services.scraper import ZendeskError
from src.services.sync import SyncResult
from src.services.vector_store import MarkdownDocument
from src.utils import logger

SECTION = Section(42, "Example Apps", "example-apps")
ARTICLE_URL = "https://support.optisigns.com/hc/en-us/articles/123-Example"


@pytest.fixture
def cli(tmp_path, monkeypatch):
    client = MagicMock()
    context = MagicMock()
    context.__enter__.return_value = client
    monkeypatch.setattr(main, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main, "load_environment", lambda: None)
    monkeypatch.setattr(main, "load_sections", lambda: [SECTION])
    monkeypatch.setattr(main, "openai_client", lambda: context)
    monkeypatch.setenv("VECTOR_STORE_ID", "vs_test")
    return SimpleNamespace(client=client, logs=tmp_path / "logs")


def test_sync_reports_dry_run_counts_and_utc_timestamps(cli, capsys, monkeypatch):
    result = SyncResult(total_articles=3, cleanup_pending=1)
    result.counts.update(added=1, updated=1, skipped=1)
    result.planned_changes.append("article_id=123 action=updated attachments_to_detach=1")
    monkeypatch.setattr(main, "sync_articles", lambda *args, **kwargs: result)

    assert main.main(["sync", "--dry-run"]) == 0

    report = json.loads((cli.logs / "sync-report.json").read_text(encoding="utf-8"))
    started = datetime.fromisoformat(report["started_at"])
    finished = datetime.fromisoformat(report["finished_at"])
    assert started.tzinfo == finished.tzinfo == UTC
    assert started <= finished
    assert report["mode"] == "dry-run"
    assert report["status"] == "success"
    assert report["total_articles"] == 3
    assert (report["added"], report["updated"], report["skipped"], report["failed"]) == (1, 1, 1, 0)
    assert report["files_indexed"] == report["estimated_chunks_indexed"] == 0
    assert report["cleanup_pending"] == 1
    assert report["planned_changes"] == result.planned_changes
    log = (cli.logs / "daily-job.log").read_text(encoding="utf-8")
    output = capsys.readouterr()
    for text in ("Sync started mode=dry-run", "Would sync article_id=123", "status=success"):
        assert text in log
        assert text in output.out
    assert output.err == ""


def test_sync_records_fatal_failure_with_unknown_total_and_redacts_keys(cli, capsys, monkeypatch):
    secret = "test-openai-secret"
    monkeypatch.setenv("OPENAI_API_KEY", secret)

    def stop(*args, **kwargs):
        raise ZendeskError(f"Zendesk unavailable\ncontext={secret}")

    monkeypatch.setattr(main, "sync_articles", stop)

    assert main.main([]) == 1

    report_text = (cli.logs / "sync-report.json").read_text(encoding="utf-8")
    report = json.loads(report_text)
    log = (cli.logs / "daily-job.log").read_text(encoding="utf-8")
    error_output = capsys.readouterr().err
    assert report["status"] == "failed"
    assert report["mode"] == "sync"
    assert report["total_articles"] is None
    assert report["failed"] == report["files_indexed"] == 0
    assert report["errors"] == [r"Zendesk unavailable\ncontext=[redacted]"]
    for text in (report_text, log, error_output):
        assert secret not in text
        assert "[redacted]" in text


def test_sync_reports_partial_failure_and_keeps_indexing_metrics(cli, monkeypatch):
    result = SyncResult(total_articles=2, files_indexed=1, estimated_chunks_indexed=3)
    result.counts["added"] = 1
    result.errors.append("article_id=123 indexing failed")
    monkeypatch.setattr(main, "sync_articles", lambda *args, **kwargs: result)

    assert main.main([]) == 1

    report = json.loads((cli.logs / "sync-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["added"] == report["failed"] == report["files_indexed"] == 1
    assert report["estimated_chunks_indexed"] == 3
    assert report["errors"] == result.errors


def test_upload_logs_progress_via_shared_indexing_code(cli, capsys, monkeypatch):
    document = MarkdownDocument(
        123, SECTION.id, ARTICLE_URL, "123-example.md",
        f"# Example\n\nArticle URL: {ARTICLE_URL}\n\nInstructions.\n".encode(),
    )
    monkeypatch.setattr(main, "load_documents", lambda *args: [document])
    monkeypatch.setattr("src.services.vector_store.estimate_chunks", lambda content: 2)
    files = cli.client.vector_stores.files
    files.list.return_value = []
    cli.client.files.create.return_value.id = "file-test"
    files.create.return_value = SimpleNamespace(id="file-test", status="in_progress")
    files.poll.return_value = SimpleNamespace(id="file-test", status="completed")

    assert main.main(["upload", "--article-id", "123"]) == 0

    log = (cli.logs / "upload.log").read_text(encoding="utf-8")
    output = capsys.readouterr()
    for event in (
        "article_id=123 uploading Markdown", "article_id=123 attaching uploaded file",
        "article_id=123 waiting for indexing", "article_id=123 indexing completed",
        "files_indexed=1 skipped=0 estimated_chunks_indexed=2",
    ):
        assert event in log
        assert event in output.out
    assert output.err == ""


def test_failed_report_write_leaves_previous_json_intact(tmp_path, monkeypatch):
    path = tmp_path / "sync-report.json"
    path.write_text('{"status": "success"}', encoding="utf-8")

    def fail(report, stream, **kwargs):
        stream.write("{")
        raise OSError("write interrupted")

    monkeypatch.setattr(logger.json, "dump", fail)
    with pytest.raises(OSError, match="write interrupted"):
        logger.write_report(path, {"status": "failed"})

    assert json.loads(path.read_text(encoding="utf-8")) == {"status": "success"}
    assert list(tmp_path.iterdir()) == [path]
