"""Opt-in PostgreSQL concurrency proof for active-assignment partial indexes."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.app.persistence.models import (
    AmbulanceRecord,
    AssignmentRecord,
    HospitalRecord,
    IncidentRecord,
)

_DATABASE_URL = os.getenv("LAST_MILE_POSTGRES_TEST_URL")
_TEST_ACK = os.getenv("LAST_MILE_POSTGRES_TEST_ACK")


async def _race_insert(
    sessions: async_sessionmaker,
    *,
    start: asyncio.Event,
    assignment_id: str,
    incident_id: str,
    ambulance_id: str,
    hospital_id: str,
) -> bool:
    await start.wait()
    try:
        async with sessions.begin() as session:
            session.add(
                AssignmentRecord(
                    id=assignment_id,
                    incident_id=incident_id,
                    ambulance_id=ambulance_id,
                    hospital_id=hospital_id,
                    state="DISPATCHED",
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False


@pytest.mark.external
@pytest.mark.integration
@pytest.mark.skipif(
    not _DATABASE_URL or _TEST_ACK != "local-disposable",
    reason=(
        "set LAST_MILE_POSTGRES_TEST_URL and "
        "LAST_MILE_POSTGRES_TEST_ACK=local-disposable"
    ),
)
async def test_postgres_serializes_active_assignment_races_and_allows_reuse_after_release() -> None:
    assert _DATABASE_URL is not None
    assert _DATABASE_URL.startswith("postgresql+asyncpg://")
    engine = create_async_engine(_DATABASE_URL, pool_pre_ping=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    token = uuid.uuid4().hex[:10]
    hospital_id = str(uuid.uuid4())
    incident_ids = [str(uuid.uuid4()) for _ in range(3)]
    ambulance_ids = [str(uuid.uuid4()) for _ in range(3)]
    assignment_ids = [str(uuid.uuid4()) for _ in range(5)]
    try:
        async with sessions.begin() as session:
            session.add(
                HospitalRecord(
                    id=hospital_id,
                    code=f"PG-H-{token}",
                    name="PostgreSQL invariant fixture",
                    status="OPERATING",
                    latitude=19.0,
                    longitude=72.85,
                    capabilities=["SIM_ED"],
                    total_units=10,
                )
            )
            for index, ambulance_id in enumerate(ambulance_ids):
                session.add(
                    AmbulanceRecord(
                        id=ambulance_id,
                        code=f"PG-A-{token}-{index}",
                        vehicle_type="ALS",
                        status="AVAILABLE",
                        latitude=19.0,
                        longitude=72.85,
                        capabilities=["ALS"],
                        home_zone="TEST",
                    )
                )
            for index, incident_id in enumerate(incident_ids):
                session.add(
                    IncidentRecord(
                        id=incident_id,
                        public_reference=f"PG-{token}-{index}",
                        status="AWAITING_DISPATCH",
                        source_mode="text",
                        scenario_id=f"postgres-assignment-race-{token}-{index}",
                    )
                )

        same_ambulance_start = asyncio.Event()
        same_ambulance_tasks = [
            asyncio.create_task(
                _race_insert(
                    sessions,
                    start=same_ambulance_start,
                    assignment_id=assignment_ids[index],
                    incident_id=incident_ids[index],
                    ambulance_id=ambulance_ids[0],
                    hospital_id=hospital_id,
                )
            )
            for index in range(2)
        ]
        same_ambulance_start.set()
        assert sorted(await asyncio.gather(*same_ambulance_tasks)) == [False, True]

        async with sessions.begin() as session:
            active = await session.scalar(
                select(AssignmentRecord).where(
                    AssignmentRecord.ambulance_id == ambulance_ids[0],
                    AssignmentRecord.state == "DISPATCHED",
                )
            )
            assert active is not None
            active.state = "RELEASED"

        async with sessions.begin() as session:
            session.add(
                AssignmentRecord(
                    id=assignment_ids[2],
                    incident_id=(
                        incident_ids[1]
                        if active.incident_id == incident_ids[0]
                        else incident_ids[0]
                    ),
                    ambulance_id=ambulance_ids[0],
                    hospital_id=hospital_id,
                    state="DISPATCHED",
                )
            )

        same_incident_start = asyncio.Event()
        same_incident_tasks = [
            asyncio.create_task(
                _race_insert(
                    sessions,
                    start=same_incident_start,
                    assignment_id=assignment_ids[3 + index],
                    incident_id=incident_ids[2],
                    ambulance_id=ambulance_ids[1 + index],
                    hospital_id=hospital_id,
                )
            )
            for index in range(2)
        ]
        same_incident_start.set()
        assert sorted(await asyncio.gather(*same_incident_tasks)) == [False, True]
    finally:
        async with sessions.begin() as session:
            await session.execute(
                delete(AssignmentRecord).where(AssignmentRecord.id.in_(assignment_ids))
            )
            await session.execute(
                delete(IncidentRecord).where(IncidentRecord.id.in_(incident_ids))
            )
            await session.execute(
                delete(AmbulanceRecord).where(AmbulanceRecord.id.in_(ambulance_ids))
            )
            await session.execute(delete(HospitalRecord).where(HospitalRecord.id == hospital_id))
        await engine.dispose()
