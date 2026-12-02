"""Run the scheduled sync and publish a counts-only log to Spaces."""

import argparse
import json
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from main import run_sync
from src.config import require_env
from src.utils.logger import utc_timestamp

PUBLIC_REPORT_FIELDS = (
    "started_at",
    "finished_at",
    "mode",
    "status",
    "total_articles",
    "added",
    "updated",
    "skipped",
    "failed",
    "files_indexed",
    "estimated_chunks_indexed",
    "attachments_detached",
    "cleanup_pending",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="preview without updating the store")
    args = parser.parse_args()
    mode = "dry-run" if args.dry_run else "sync"
    latest_key = "latest-dry-run.log" if args.dry_run else "latest.log"

    try:
        bucket = require_env("SPACES_BUCKET")
        region = require_env("SPACES_REGION")
        client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=f"https://{region}.digitaloceanspaces.com",
            aws_access_key_id=require_env("SPACES_ACCESS_KEY_ID"),
            aws_secret_access_key=require_env("SPACES_SECRET_ACCESS_KEY"),
            config=Config(
                connect_timeout=5,
                read_timeout=15,
                retries={"mode": "standard", "total_max_attempts": 3},
                s3={"addressing_style": "virtual"},
            ),
        )
        with closing(client) as spaces, TemporaryDirectory() as temp_dir:
            logs_dir = Path(temp_dir)
            started_at = utc_timestamp()
            exit_code = run_sync(args, logs_dir=logs_dir)
            report_path = logs_dir / "sync-report.json"
            if report_path.is_file():
                report = json.loads(report_path.read_text(encoding="utf-8"))
                summary = {field: report[field] for field in PUBLIC_REPORT_FIELDS}
            else:
                exit_code = 1
                summary = {
                    "started_at": started_at,
                    "finished_at": utc_timestamp(),
                    "mode": mode,
                    "status": "failed",
                    "report_available": False,
                }

            body = (json.dumps(summary, indent=2) + "\n").encode("utf-8")
            run_key = f"runs/{started_at[:10]}/{mode}-{uuid4().hex}.log"
            spaces.put_object(
                Bucket=bucket,
                Key=run_key,
                Body=body,
                ContentType="text/plain; charset=utf-8",
            )
            spaces.put_object(
                Bucket=bucket,
                Key=latest_key,
                Body=body,
                ACL="public-read",
                ContentType="text/plain; charset=utf-8",
                CacheControl="no-store",
            )
            print(f"Published Spaces log: {latest_key} (archive: {run_key})")
            return exit_code
    except ValueError as exc:
        print(f"DigitalOcean job configuration or report error: {exc}", file=sys.stderr)
    except (BotoCoreError, ClientError) as exc:
        print(f"Could not publish the job log to Spaces ({type(exc).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
