"""Prometheus metrics registry and multi-container operational telemetry collector."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from fastapi import Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import (
    CounterMetricFamily,
    GaugeMetricFamily,
    HistogramMetricFamily,
)
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.models.garments import Garment
from app.models.privacy import DeletionRequest
from app.models.profiles import PersonProfile
from app.models.tryon import TryOnJob
from app.ports.job_dispatcher import QueueNames

logger = structlog.get_logger(__name__)

# Process-local registry for HTTP request telemetry
HTTP_REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS_TOTAL = Counter(
    "fitmirror_http_requests_total",
    "Total HTTP requests handled by the FitMirror API control plane.",
    labelnames=["method", "route", "status_class"],
    registry=HTTP_REGISTRY,
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "fitmirror_http_request_duration_seconds",
    "HTTP request latency distribution in seconds.",
    labelnames=["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0),
    registry=HTTP_REGISTRY,
)

PROVIDER_LATENCY_BUCKETS_SEC = (1.0, 3.0, 5.0, 10.0, 15.0, 20.0, 30.0, 60.0, 90.0)


def normalize_route_label(request: Request) -> str:
    """Resolve low-cardinality FastAPI route template path or safe fallback."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return "unmatched"


def record_http_request(*, method: str, route: str, status_code: int, duration_sec: float) -> None:
    """Update HTTP availability and latency metrics for non-scrape endpoints."""
    status_class = f"{status_code // 100}xx"
    HTTP_REQUESTS_TOTAL.labels(
        method=method.upper(),
        route=route,
        status_class=status_class,
    ).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(
        method=method.upper(),
        route=route,
    ).observe(max(0.0, duration_sec))


async def _collect_redis_metrics(app: Any) -> tuple[dict[str, int], dict[str, int], bool]:
    redis_client = getattr(app.state, "redis_client", None)
    if redis_client is None:
        return {}, {}, False

    queues = (QueueNames.CPU_TASKS, QueueNames.MAINTENANCE)
    depths: dict[str, int] = {}
    dlq_counts: dict[str, int] = {}
    try:
        async with asyncio.timeout(1.5):
            async with redis_client.pipeline(transaction=False) as pipe:
                for q in queues:
                    pipe.llen(q)
                    pipe.llen(f"dlq:{q}")
                values = await pipe.execute()
        for idx, q in enumerate(queues):
            depths[q] = int(values[idx * 2] or 0)
            dlq_counts[q] = int(values[idx * 2 + 1] or 0)
        return depths, dlq_counts, True
    except (RedisError, TimeoutError, OSError) as exc:
        logger.warning("metrics_redis_collection_failed", error_type=type(exc).__name__)
        return {}, {}, False


async def _collect_db_snapshot(app: Any, settings: Settings) -> tuple[dict[str, Any], bool]:
    session_factory = getattr(app.state, "session_factory", None)
    if session_factory is None:
        return {}, False

    now = datetime.now(UTC)
    stuck_cutoff = now - timedelta(seconds=settings.stuck_job_threshold_seconds)
    approaching_cutoff = now + timedelta(hours=settings.deletion_sla_alert_threshold_hours)

    try:
        async with asyncio.timeout(1.5):
            async with session_factory() as db:
                # 1. Try-on jobs summary grouped by status, provider, cache_hit
                job_rows = (
                    await db.execute(
                        select(
                            TryOnJob.status,
                            TryOnJob.provider,
                            TryOnJob.cache_hit,
                            TryOnJob.error_code,
                            func.count(TryOnJob.id),
                            func.coalesce(func.sum(TryOnJob.estimated_cost_usd), 0),
                        ).group_by(
                            TryOnJob.status,
                            TryOnJob.provider,
                            TryOnJob.cache_hit,
                            TryOnJob.error_code,
                        )
                    )
                ).all()

                # 2. Uncached AI provider duration samples for P50/P95 histogram buckets
                duration_rows = (
                    await db.execute(
                        select(TryOnJob.provider, TryOnJob.duration_ms).where(
                            TryOnJob.cache_hit.is_(False),
                            TryOnJob.duration_ms.is_not(None),
                        )
                    )
                ).all()

                # 3. Stuck jobs across async queues
                stuck_tryon = int(
                    (
                        await db.execute(
                            select(func.count(TryOnJob.id)).where(
                                TryOnJob.status.in_(
                                    ("queued", "processing", "retrying", "moderating")
                                ),
                                TryOnJob.queued_at < stuck_cutoff,
                            )
                        )
                    ).scalar_one()
                    or 0
                )
                stuck_profiles = int(
                    (
                        await db.execute(
                            select(func.count(PersonProfile.id)).where(
                                PersonProfile.validation_status == "validating",
                                PersonProfile.updated_at < stuck_cutoff,
                                PersonProfile.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one()
                    or 0
                )
                stuck_garments = int(
                    (
                        await db.execute(
                            select(func.count(Garment.id)).where(
                                Garment.extraction_status == "processing",
                                Garment.updated_at < stuck_cutoff,
                                Garment.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one()
                    or 0
                )

                # 4. Deletion request states & 72h SLA monitoring
                deletion_rows = (
                    await db.execute(
                        select(DeletionRequest.status, func.count(DeletionRequest.id)).group_by(
                            DeletionRequest.status
                        )
                    )
                ).all()
                sla_approaching = int(
                    (
                        await db.execute(
                            select(func.count(DeletionRequest.id)).where(
                                DeletionRequest.status.in_(
                                    ("pending", "s3_purged", "failed_retry")
                                ),
                                DeletionRequest.sla_deadline_at >= now,
                                DeletionRequest.sla_deadline_at <= approaching_cutoff,
                            )
                        )
                    ).scalar_one()
                    or 0
                )
                sla_breached = int(
                    (
                        await db.execute(
                            select(func.count(DeletionRequest.id)).where(
                                DeletionRequest.status.in_(
                                    ("pending", "s3_purged", "failed_retry")
                                ),
                                DeletionRequest.sla_deadline_at < now,
                            )
                        )
                    ).scalar_one()
                    or 0
                )

        return {
            "job_rows": job_rows,
            "duration_rows": duration_rows,
            "stuck": {
                "tryon_jobs": stuck_tryon,
                "profile_validations": stuck_profiles,
                "garment_extractions": stuck_garments,
            },
            "deletion_rows": deletion_rows,
            "sla_approaching": sla_approaching,
            "sla_breached": sla_breached,
        }, True
    except (SQLAlchemyError, TimeoutError, OSError) as exc:
        logger.warning("metrics_db_collection_failed", error_type=type(exc).__name__)
        return {}, False


class _OperationalSnapshotCollector:
    """Ephemeral Prometheus Collector emitting point-in-time DB & Redis snapshots."""

    def __init__(
        self,
        *,
        settings: Settings,
        depths: dict[str, int],
        dlq_counts: dict[str, int],
        redis_up: bool,
        db_data: dict[str, Any],
        db_up: bool,
    ) -> None:
        self._settings = settings
        self._depths = depths
        self._dlq_counts = dlq_counts
        self._redis_up = redis_up
        self._db_data = db_data
        self._db_up = db_up

    def collect(self):
        collector_up = GaugeMetricFamily(
            "fitmirror_metrics_collector_up",
            "Health of authoritative backing stores during Prometheus scrape (1=up, 0=degraded).",
            labels=["source"],
        )
        collector_up.add_metric(["redis"], 1.0 if self._redis_up else 0.0)
        collector_up.add_metric(["postgres"], 1.0 if self._db_up else 0.0)
        yield collector_up

        queue_depth = GaugeMetricFamily(
            "fitmirror_queue_depth",
            "Current pending tasks in Taskiq Redis queues.",
            labels=["queue"],
        )
        dlq_gauge = GaugeMetricFamily(
            "fitmirror_dlq_jobs",
            "Current captured dead-letter failure entries per Redis queue.",
            labels=["queue"],
        )
        if self._redis_up:
            for q, depth in self._depths.items():
                queue_depth.add_metric([q], float(depth))
            for q, dlq_len in self._dlq_counts.items():
                dlq_gauge.add_metric([q], float(dlq_len))
        yield queue_depth
        yield dlq_gauge

        if not self._db_up:
            return

        jobs_total = CounterMetricFamily(
            "fitmirror_tryon_jobs_total",
            "Total persisted try-on jobs across workers and API.",
            labels=["status", "provider", "cache_hit"],
        )
        provider_failures = CounterMetricFamily(
            "fitmirror_tryon_provider_failures_total",
            "Uncached try-on job failures and timeouts grouped by provider and error_code.",
            labels=["provider", "error_code"],
        )
        estimated_cost = CounterMetricFamily(
            "fitmirror_estimated_ai_cost_usd_total",
            "Informational estimated AI inference spend (USD) for admin alerts only.",
            labels=["provider"],
        )

        by_status_provider_cache: dict[tuple[str, str, str], int] = {}
        failures_by_key: dict[tuple[str, str], int] = {}
        cost_by_provider: dict[str, float] = {}
        uncached_succeeded = 0
        uncached_failed = 0

        for job_status, provider, cache_hit, error_code, cnt, cost_sum in self._db_data["job_rows"]:
            count_int = int(cnt or 0)
            cache_lbl = "true" if cache_hit else "false"
            s_key = (str(job_status), str(provider), cache_lbl)
            by_status_provider_cache[s_key] = by_status_provider_cache.get(s_key, 0) + count_int

            if not cache_hit:
                if job_status == "succeeded":
                    uncached_succeeded += count_int
                elif job_status in ("failed", "timed_out") and error_code != "MODERATION_BLOCKED":
                    uncached_failed += count_int

                if job_status in ("failed", "timed_out"):
                    f_key = (str(provider), str(error_code or "UNKNOWN"))
                    failures_by_key[f_key] = failures_by_key.get(f_key, 0) + count_int

                if job_status != "cancelled":
                    recorded_cost = float(cost_sum or 0.0)
                    fallback_cost = (
                        count_int * self._settings.estimated_tryon_cost_usd
                        if recorded_cost == 0.0 and job_status == "succeeded"
                        else recorded_cost
                    )
                    cost_by_provider[str(provider)] = (
                        cost_by_provider.get(str(provider), 0.0) + fallback_cost
                    )

        for (job_status, provider, cache_lbl), cnt in by_status_provider_cache.items():
            jobs_total.add_metric([job_status, provider, cache_lbl], float(cnt))
        for (provider, err), cnt in failures_by_key.items():
            provider_failures.add_metric([provider, err], float(cnt))
        for provider, usd in cost_by_provider.items():
            estimated_cost.add_metric([provider], usd)

        yield jobs_total
        yield provider_failures
        yield estimated_cost

        denom = uncached_succeeded + uncached_failed
        success_ratio = float(uncached_succeeded) / float(denom) if denom > 0 else 1.0
        success_gauge = GaugeMetricFamily(
            "fitmirror_tryon_successful_generation_ratio",
            "Ratio of uncached accepted try-on jobs completing succeeded (excluding moderation).",
        )
        success_gauge.add_metric([], success_ratio)
        yield success_gauge

        dur_hist = HistogramMetricFamily(
            "fitmirror_tryon_provider_duration_seconds",
            "AI provider execution duration histogram across uncached try-on jobs.",
            labels=["provider"],
        )
        durations_by_provider: dict[str, list[float]] = {}
        for provider, dur_ms in self._db_data["duration_rows"]:
            sec = max(0.0, float(dur_ms) / 1000.0)
            durations_by_provider.setdefault(str(provider), []).append(sec)

        for provider, vals in durations_by_provider.items():
            buckets: list[tuple[str, float]] = []
            for bound in PROVIDER_LATENCY_BUCKETS_SEC:
                buckets.append((str(bound), float(sum(1 for v in vals if v <= bound))))
            buckets.append(("+Inf", float(len(vals))))
            dur_hist.add_metric([provider], buckets=buckets, sum_value=sum(vals))
        yield dur_hist

        stuck_gauge = GaugeMetricFamily(
            "fitmirror_stuck_jobs",
            "Count of active async jobs older than stuck_job_threshold_seconds.",
            labels=["kind"],
        )
        for kind, cnt in self._db_data["stuck"].items():
            stuck_gauge.add_metric([kind], float(cnt))
        yield stuck_gauge

        del_gauge = GaugeMetricFamily(
            "fitmirror_deletion_requests",
            "Deletion requests count grouped by 72h lifecycle status.",
            labels=["status"],
        )
        for d_status, cnt in self._db_data["deletion_rows"]:
            del_gauge.add_metric([str(d_status)], float(cnt))
        yield del_gauge

        sla_approaching = GaugeMetricFamily(
            "fitmirror_deletion_sla_approaching",
            "Pending deletion requests inside the final SLA warning window.",
        )
        sla_approaching.add_metric([], float(self._db_data["sla_approaching"]))
        yield sla_approaching

        sla_breached = GaugeMetricFamily(
            "fitmirror_deletion_sla_breached",
            "Pending deletion requests past the 72h SLA deadline.",
        )
        sla_breached.add_metric([], float(self._db_data["sla_breached"]))
        yield sla_breached


async def render_prometheus_metrics(request: Request) -> Response:
    """Expose Prometheus metrics combining HTTP runtime telemetry with DB/Redis snapshots."""
    settings: Settings = request.app.state.settings
    base_payload = generate_latest(HTTP_REGISTRY)

    (depths, dlq_counts, redis_up), (db_data, db_up) = await asyncio.gather(
        _collect_redis_metrics(request.app),
        _collect_db_snapshot(request.app, settings),
    )

    scrape_registry = CollectorRegistry()
    scrape_registry.register(
        _OperationalSnapshotCollector(
            settings=settings,
            depths=depths,
            dlq_counts=dlq_counts,
            redis_up=redis_up,
            db_data=db_data,
            db_up=db_up,
        )
    )
    snapshot_payload = generate_latest(scrape_registry)
    return Response(content=base_payload + snapshot_payload, media_type=CONTENT_TYPE_LATEST)


class HttpRequestTimer:
    """Lightweight monotonic request latency helper."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    def elapsed_seconds(self) -> float:
        return time.perf_counter() - self._start
