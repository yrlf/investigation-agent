"""S3-backend coverage for OpenRCADataSource via moto.

Mirrors a subset of the local-path tests but with the bundled sample dataset
uploaded into a moto-backed S3 bucket and accessed through ``fsspec`` /
``s3fs``. Confirms that the refactor preserves behaviour across a remote
filesystem.

We use ``ThreadedMotoServer`` rather than the ``mock_aws`` decorator because
``s3fs`` is async (built on ``aiobotocore``) and the decorator-style mock does
not intercept the async response codec — it produces ``TypeError: object
bytes can't be used in 'await' expression``. A real local HTTP server avoids
that by letting aiobotocore talk to it like any other endpoint.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pytest
import s3fs
from moto.server import ThreadedMotoServer

from src.datasources.openrca import OpenRCADataSource

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_ROOT = ROOT / "data" / "openrca_sample"
BUCKET = "test-openrca-bucket"
PREFIX = "openrca"


@pytest.fixture
def s3_bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Spin up a moto S3 endpoint, upload the sample, yield the s3:// URI."""
    server = ThreadedMotoServer(port=0)
    server.start()
    try:
        _host, port = server._server.server_address  # noqa: SLF001
        endpoint = f"http://127.0.0.1:{port}"

        # Both boto3 and aiobotocore honour AWS_ENDPOINT_URL on recent
        # versions; AWS_ENDPOINT_URL_S3 wins for s3-specific resolution.
        monkeypatch.setenv("AWS_ENDPOINT_URL", endpoint)
        monkeypatch.setenv("AWS_ENDPOINT_URL_S3", endpoint)
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setenv("AWS_REGION", "us-east-1")

        # Drop any S3FileSystem cached from earlier tests so the next call
        # rebuilds with the moto endpoint above.
        s3fs.S3FileSystem.clear_instance_cache()

        client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        for path in SAMPLE_ROOT.rglob("*"):
            if not path.is_file():
                continue
            key = f"{PREFIX}/" + path.relative_to(SAMPLE_ROOT).as_posix()
            client.upload_file(str(path), BUCKET, key)

        yield f"s3://{BUCKET}/{PREFIX}"
    finally:
        s3fs.S3FileSystem.clear_instance_cache()
        server.stop()


@pytest.fixture
def ds(s3_bucket: str) -> OpenRCADataSource:
    return OpenRCADataSource(dataset_root=s3_bucket, system="Bank")


def _alarm_window() -> tuple[datetime, datetime]:
    start = datetime(2024, 3, 15, 9, 58, tzinfo=timezone.utc)
    end = datetime(2024, 3, 15, 10, 8, tzinfo=timezone.utc)
    return start, end


def test_describe_reports_s3_protocol(ds: OpenRCADataSource) -> None:
    info = ds.describe()
    assert info["available"] is True
    assert info["protocol"] == "s3"
    assert "2024_03_15" in info["dates"]


def test_list_components_finds_sample_services(ds: OpenRCADataSource) -> None:
    components = set(ds.list_components())
    assert {"order-service", "payment-service"}.issubset(components)


def test_query_logs_filters_by_component(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    rows = ds.query_logs(start, end, component="order-service")
    assert rows, "expected at least one log row for order-service"
    assert all("order-service" in e.component for e in rows)


def test_query_metrics_returns_throttle_signal(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    points = ds.query_metrics(
        start, end, component="order-service", kpi="cpu_throttle_pct"
    )
    assert points
    peak = max(p.value for p in points)
    assert peak > 50


def test_query_traces_filters_by_min_duration(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    slow = ds.query_traces(start, end, min_duration_ms=750)
    assert slow
    assert all(s.duration_ms >= 750 for s in slow)


def test_load_records_loads_ground_truth(ds: OpenRCADataSource) -> None:
    records = ds.load_records()
    assert records and records[0]["root cause component"] == "order-service"
