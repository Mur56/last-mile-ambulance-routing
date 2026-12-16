"""Separate PostgreSQL-outbox to Valkey Streams relay process."""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol, cast

from prometheus_client import start_http_server
from sqlalchemy import func, select
from sqlalchemy.orm import aliased
from valkey.asyncio import Valkey

from backend.app.events.contracts import canonical_json, canonical_sha256
from backend.app.operational_metrics import (
    EVENT_DELIVERY_DURATION,
    OUTBOX_OLDEST_PENDING,
    OUTBOX_PENDING,
    OUTBOX_PUBLISH,
)
from backend.app.persistence.database import Database
from backend.app.persistence.models import EventRecord, OutboxRecord, utc_now
from backend.app.settings import Settings

LOGGER = logging.getLogger("last_mile.outbox_relay")
_STREAM_ID = re.compile(r"^[0-9]+-[0-9]+$")


class StreamClient(Protocol):
    async def xadd(
        self,
        name: str,
        fields: Mapping[str, str],
        *,
        maxlen: int,
        approximate: bool,
    ) -> str | bytes: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class RelayBatchResult:
    published: int = 0
    failed: int = 0


class EnvelopeIntegrityError(RuntimeError):
    pass


class RelayConfigurationError(RuntimeError):
    pass


class ValkeyOutboxRelay:
    """Publish pending rows at least once; consumers deduplicate by stable event ID."""

    def __init__(
        self,
        settings: Settings,
        database: Database,
        client: StreamClient,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.database = database
        self.client = client
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings, database: Database) -> ValkeyOutboxRelay:
        if settings.valkey_events_url is None:
            raise RelayConfigurationError("VALKEY_EVENTS_URL_REQUIRED")
        client = Valkey.from_url(
            settings.valkey_events_url,
            decode_responses=True,
            socket_connect_timeout=settings.valkey_connect_timeout_s,
            socket_timeout=settings.valkey_socket_timeout_s,
            health_check_interval=30,
        )
        return cls(settings, database, cast(StreamClient, client))

    async def publish_once(self, *, limit: int | None = None) -> RelayBatchResult:
        maximum = self.settings.valkey_outbox_batch_size if limit is None else limit
        if maximum <= 0 or maximum > self.settings.valkey_outbox_batch_size:
            raise ValueError("Relay limit must be within the configured batch size")

        published = 0
        failed = 0
        for _ in range(maximum):
            outcome = await self._publish_next()
            if outcome is None:
                break
            if outcome == "published":
                published += 1
            else:
                failed += 1
        await self._refresh_backlog_metrics()
        return RelayBatchResult(published=published, failed=failed)

    async def run_forever(self) -> None:
        while True:
            try:
                result = await self.publish_once()
            except Exception as exc:
                LOGGER.error("outbox relay cycle failed: %s", _error_code(exc))
                await self._sleep(self.settings.valkey_retry_max_s)
                continue
            if result.published or result.failed:
                LOGGER.info(
                    "outbox relay cycle completed: published=%d failed=%d",
                    result.published,
                    result.failed,
                )
            if result.published == 0:
                await self._sleep(self.settings.valkey_relay_poll_interval_s)

    async def close(self) -> None:
        await self.client.aclose()

    async def _publish_next(self) -> Literal["published", "failed"] | None:
        now = utc_now()
        candidate_event = aliased(EventRecord)
        prior_event = aliased(EventRecord)
        prior_outbox = aliased(OutboxRecord)
        earlier_pending_for_incident = (
            select(prior_outbox.id)
            .join(prior_event, prior_outbox.event_id == prior_event.id)
            .where(
                prior_outbox.destination == "VALKEY_EVENTS",
                prior_outbox.state == "PENDING",
                prior_event.incident_id == candidate_event.incident_id,
                prior_event.incident_sequence < candidate_event.incident_sequence,
            )
            .exists()
        )
        async with self.database.sessions() as session:
            async with session.begin():
                row = await session.scalar(
                    select(OutboxRecord)
                    .join(candidate_event, OutboxRecord.event_id == candidate_event.id)
                    .where(
                        OutboxRecord.destination == "VALKEY_EVENTS",
                        OutboxRecord.state == "PENDING",
                        OutboxRecord.next_attempt_at <= now,
                        ~earlier_pending_for_incident,
                    )
                    .order_by(OutboxRecord.created_at, OutboxRecord.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if row is None:
                    return None

                row.attempt_count += 1
                try:
                    envelope_json = canonical_json(row.envelope)
                    if canonical_sha256(row.envelope) != row.envelope_sha256:
                        raise EnvelopeIntegrityError("OUTBOX_ENVELOPE_HASH_MISMATCH")
                    stream_id = await self.client.xadd(
                        self.settings.valkey_stream_key,
                        {
                            "event_id": row.event_id,
                            "envelope": envelope_json,
                            "envelope_sha256": row.envelope_sha256,
                        },
                        maxlen=self.settings.valkey_stream_maxlen,
                        approximate=True,
                    )
                    normalized_stream_id = _normalize_stream_id(stream_id)
                except Exception as exc:
                    row.last_error_code = _error_code(exc)
                    row.next_attempt_at = now + timedelta(
                        seconds=self._retry_delay(row.attempt_count)
                    )
                    OUTBOX_PUBLISH.labels("failed").inc()
                    return "failed"

                published_at = utc_now()
                row.state = "PUBLISHED"
                row.stream_id = normalized_stream_id
                row.last_error_code = None
                row.published_at = published_at
                created_at = _as_utc(row.created_at)
                EVENT_DELIVERY_DURATION.labels("valkey_streams").observe(
                    max(0.0, (published_at - created_at).total_seconds())
                )
                OUTBOX_PUBLISH.labels("published").inc()
                return "published"

    async def _refresh_backlog_metrics(self) -> None:
        async with self.database.sessions() as session:
            pending_count, oldest = (
                await session.execute(
                    select(func.count(), func.min(OutboxRecord.created_at)).where(
                        OutboxRecord.destination == "VALKEY_EVENTS",
                        OutboxRecord.state == "PENDING",
                    )
                )
            ).one()
        count = int(pending_count or 0)
        OUTBOX_PENDING.set(count)
        OUTBOX_OLDEST_PENDING.set(
            max(0.0, (utc_now() - _as_utc(oldest)).total_seconds()) if oldest else 0.0
        )

    def _retry_delay(self, attempt_count: int) -> float:
        exponent = min(max(0, attempt_count - 1), 16)
        return float(
            min(
                self.settings.valkey_retry_max_s,
                self.settings.valkey_retry_base_s * (2**exponent),
            )
        )


def _normalize_stream_id(value: str | bytes) -> str:
    normalized = value.decode("ascii") if isinstance(value, bytes) else value
    if not _STREAM_ID.fullmatch(normalized):
        raise ValueError("VALKEY_INVALID_STREAM_ID")
    return normalized


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _error_code(exc: Exception) -> str:
    return type(exc).__name__.upper()[:100]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--once",
        action="store_true",
        help="Publish one bounded due batch, report counts, and exit.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="One-shot row limit; must not exceed VALKEY_OUTBOX_BATCH_SIZE.",
    )
    return parser


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    # The relay has no edge/host network; this listener is reachable only from
    # Prometheus on the internal Compose network.
    start_http_server(settings.outbox_metrics_port, addr="0.0.0.0")  # noqa: S104
    database = Database(settings)
    try:
        relay = ValkeyOutboxRelay.from_settings(settings, database)
    except RelayConfigurationError as exc:
        LOGGER.error("outbox relay is not configured: %s", _error_code(exc))
        await database.close()
        return 2

    try:
        if args.once:
            result = await relay.publish_once(limit=args.limit)
            LOGGER.info(
                "outbox relay one-shot completed: published=%d failed=%d",
                result.published,
                result.failed,
            )
            return 1 if result.failed else 0
        await relay.run_forever()
        return 0
    finally:
        await relay.close()
        await database.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
