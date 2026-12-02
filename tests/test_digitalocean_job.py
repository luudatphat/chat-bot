import json
import sys
from types import SimpleNamespace

import boto3
import pytest
from botocore.stub import Stubber

from deploy import digitalocean_job
from src.services.sync import SyncResult


@pytest.mark.parametrize(
    ("mode", "error", "latest_key"),
    [
        ("dry-run", None, "latest-dry-run.log"),
        ("sync", None, "latest.log"),
        ("sync", "private error details", "latest.log"),
    ],
)
def test_job_publishes_public_summary(monkeypatch, mode, error, latest_key):
    argv = ["digitalocean_job"]
    if mode == "dry-run":
        argv.append("--dry-run")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setenv("SPACES_BUCKET", "test-logs")
    monkeypatch.setenv("SPACES_REGION", "sgp1")
    monkeypatch.setenv("SPACES_ACCESS_KEY_ID", "test-key")
    monkeypatch.setenv("SPACES_SECRET_ACCESS_KEY", "test-secret")
    started_at = "2026-12-02T12:00:00Z"
    monkeypatch.setattr(digitalocean_job, "utc_timestamp", lambda: started_at)
    monkeypatch.setattr(digitalocean_job, "uuid4", lambda: SimpleNamespace(hex="test-run"))

    report = SyncResult(total_articles=35, planned_changes=["private plan"]).report(
        mode=mode, started_at=started_at, run_error=error
    )

    def run_sync(args, *, logs_dir):
        assert args.dry_run == (mode == "dry-run")
        (logs_dir / "sync-report.json").write_text(json.dumps(report), encoding="utf-8")
        return int(error is not None)

    monkeypatch.setattr(digitalocean_job, "run_sync", run_sync)
    client = boto3.client(
        "s3", region_name="sgp1", aws_access_key_id="test-key", aws_secret_access_key="test-secret"
    )
    monkeypatch.setattr(digitalocean_job.boto3, "client", lambda *args, **kwargs: client)

    summary = dict(report)
    summary.pop("errors")
    summary.pop("planned_changes")
    params = {
        "Bucket": "test-logs",
        "Body": (json.dumps(summary, indent=2) + "\n").encode(),
        "ContentType": "text/plain; charset=utf-8",
    }
    with Stubber(client) as stub:
        stub.add_response("put_object", {}, {**params, "Key": f"runs/2026-12-02/{mode}-test-run.log"})
        stub.add_response(
            "put_object", {}, {**params, "Key": latest_key, "ACL": "public-read", "CacheControl": "no-store"}
        )
        assert digitalocean_job.main() == int(error is not None)
        stub.assert_no_pending_responses()
