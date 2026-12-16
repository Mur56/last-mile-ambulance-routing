"""Database lifecycle and deterministic synthetic seed data."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.app.audio.assets import APPROVED_ASSETS
from backend.app.settings import Settings

from .models import (
    AmbulanceRecord,
    Base,
    HospitalRecord,
    SyntheticAudioAssetRecord,
    SyntheticAudioChunkPlanRecord,
    SystemStateRecord,
)


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        url = settings.resolved_database_url()
        connect_args = (
            {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
        )
        self.engine: AsyncEngine = create_async_engine(
            url,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        if url.startswith("sqlite"):
            self._configure_sqlite(self.engine)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False, autoflush=False)

    @staticmethod
    def _configure_sqlite(engine: AsyncEngine) -> None:
        @event.listens_for(engine.sync_engine, "connect")
        def set_sqlite_pragmas(dbapi_connection: object, _: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    async def initialize(self) -> None:
        if self.settings.auto_create_schema:
            async with self.engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
        await self.seed_synthetic_resources()

    async def close(self) -> None:
        await self.engine.dispose()

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session:
            yield session

    async def seed_synthetic_resources(self) -> None:
        async with self.sessions.begin() as session:
            ambulance_count = await session.scalar(
                select(func.count()).select_from(AmbulanceRecord)
            )
            if not ambulance_count:
                ambulances = [
                    (
                        "SIM-AMB-101",
                        "ALS",
                        18.9432,
                        72.8293,
                        ["ALS", "SIM_OXYGEN_SUPPORT"],
                        "SOUTH",
                    ),
                    ("SIM-AMB-102", "BLS", 19.0178, 72.8478, ["BLS"], "CENTRAL"),
                    (
                        "SIM-AMB-103",
                        "ALS",
                        19.0760,
                        72.8777,
                        ["ALS", "SIM_PEDIATRIC_SUPPORT"],
                        "EAST",
                    ),
                    (
                        "SIM-AMB-104",
                        "BLS",
                        19.1136,
                        72.8697,
                        ["BLS", "SIM_MOBILITY_SUPPORT"],
                        "NORTH",
                    ),
                    (
                        "SIM-AMB-105",
                        "ALS",
                        19.0544,
                        72.8402,
                        ["ALS", "SIM_BARIATRIC_SUPPORT"],
                        "WEST",
                    ),
                    ("SIM-AMB-106", "BLS", 19.1645, 72.8493, ["BLS"], "NORTH_WEST"),
                ]
                for code, vehicle_type, lat, lon, capabilities, zone in ambulances:
                    session.add(
                        AmbulanceRecord(
                            id=str(uuid.uuid4()),
                            code=code,
                            vehicle_type=vehicle_type,
                            status="AVAILABLE",
                            latitude=lat,
                            longitude=lon,
                            capabilities=capabilities,
                            home_zone=zone,
                        )
                    )

            hospital_count = await session.scalar(select(func.count()).select_from(HospitalRecord))
            if not hospital_count:
                hospitals = [
                    (
                        "SIM-HOSP-SOUTH",
                        "Fictional South Response Hospital",
                        18.9718,
                        72.8194,
                        ["SIM_ED", "SIM_CARDIAC_SERVICE", "SIM_CT"],
                        3,
                    ),
                    (
                        "SIM-HOSP-CENTRAL",
                        "Fictional Central Response Hospital",
                        19.0026,
                        72.8423,
                        ["SIM_ED", "SIM_TRAUMA_SERVICE", "SIM_BURN_SERVICE"],
                        3,
                    ),
                    (
                        "SIM-HOSP-EAST",
                        "Fictional East Response Hospital",
                        19.0737,
                        72.8848,
                        ["SIM_ED", "SIM_STROKE_SERVICE", "SIM_CT", "SIM_RESPIRATORY_SUPPORT"],
                        4,
                    ),
                    (
                        "SIM-HOSP-WEST",
                        "Fictional West Response Hospital",
                        19.0572,
                        72.8349,
                        ["SIM_ED", "SIM_OBSTETRIC_SERVICE", "SIM_PEDIATRIC_EMERGENCY"],
                        3,
                    ),
                    (
                        "SIM-HOSP-NORTH",
                        "Fictional North Response Hospital",
                        19.1398,
                        72.8581,
                        ["SIM_ED", "SIM_CARDIAC_SERVICE", "SIM_RESPIRATORY_SUPPORT"],
                        2,
                    ),
                ]
                for code, name, lat, lon, capabilities, units in hospitals:
                    session.add(
                        HospitalRecord(
                            id=str(uuid.uuid4()),
                            code=code,
                            name=name,
                            status="OPERATING",
                            latitude=lat,
                            longitude=lon,
                            capabilities=capabilities,
                            total_units=units,
                        )
                    )

            state = await session.get(SystemStateRecord, "simulation")
            if state is None:
                session.add(
                    SystemStateRecord(
                        key="simulation",
                        value={
                            "running": False,
                            "step": 0,
                            "priority_enabled": False,
                            "controller_configured": False,
                            "network_hash": "synthetic-mumbai-network-v1",
                            "traffic_health": "CONTROLLER_NOT_CONFIGURED",
                            "disabled_reason": "SIMULATION_CONTROLLER_NOT_CONFIGURED",
                        },
                    )
                )

            budget_control = await session.get(SystemStateRecord, "openai_budget_control")
            if budget_control is None:
                session.add(
                    SystemStateRecord(
                        key="openai_budget_control",
                        value={"policy_version": "openai-budget-v1"},
                    )
                )

            for fixture in APPROVED_ASSETS:
                asset = await session.scalar(
                    select(SyntheticAudioAssetRecord).where(
                        SyntheticAudioAssetRecord.asset_key == fixture.key,
                        SyntheticAudioAssetRecord.asset_version == fixture.version,
                    )
                )
                if asset is None:
                    asset = SyntheticAudioAssetRecord(
                        id=str(
                            uuid.uuid5(
                                uuid.NAMESPACE_URL,
                                f"last-mile-mumbai:audio:{fixture.key}:{fixture.version}",
                            )
                        ),
                        asset_key=fixture.key,
                        asset_version=fixture.version,
                        scenario_id=fixture.scenario_id,
                        display_name=fixture.display_name,
                        approval_status="APPROVED",
                        expected_size=len(fixture.content),
                        expected_sha256=fixture.sha256,
                        mime_type=fixture.mime_type,
                        codec=fixture.codec,
                        duration_ms=fixture.duration_ms,
                        transcript_text=fixture.transcript_text,
                        language=fixture.language,
                        generator=fixture.generator,
                        generator_config_sha256=fixture.generator_config_sha256,
                        script_sha256=fixture.script_sha256,
                        source_license=fixture.source_license,
                        source_license_sha256=fixture.source_license_sha256,
                        approved_by="project-fixture-registry",
                    )
                    session.add(asset)
                    await session.flush()
                plan = await session.scalar(
                    select(SyntheticAudioChunkPlanRecord).where(
                        SyntheticAudioChunkPlanRecord.asset_id == asset.id,
                        SyntheticAudioChunkPlanRecord.plan_version == fixture.plan_version,
                    )
                )
                if plan is None:
                    session.add(
                        SyntheticAudioChunkPlanRecord(
                            id=str(
                                uuid.uuid5(
                                    uuid.NAMESPACE_URL,
                                    (
                                        "last-mile-mumbai:audio-plan:"
                                        f"{fixture.key}:{fixture.version}:{fixture.plan_version}"
                                    ),
                                )
                            ),
                            asset_id=asset.id,
                            plan_version=fixture.plan_version,
                            chunk_size_bytes=fixture.chunk_size_bytes,
                            chunk_count=len(fixture.chunks),
                            chunks=fixture.chunks,
                            plan_sha256=fixture.plan_sha256,
                        )
                    )
