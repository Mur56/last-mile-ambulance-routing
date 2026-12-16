from __future__ import annotations

from datetime import UTC, datetime

from backend.app.domain.common import EvidenceRef, GeoPoint
from backend.app.domain.resources import (
    AmbulanceSnapshot,
    AmbulanceStatus,
    HospitalCapacity,
    HospitalOperationalStatus,
    HospitalSnapshot,
)

NOW = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)


def evidence(source_id: str = "fixture") -> EvidenceRef:
    return EvidenceRef("synthetic_fixture", source_id, 1, NOW, "sha256:test")


def ambulance(
    ambulance_id: str = "amb-1", *, status: AmbulanceStatus = AmbulanceStatus.AVAILABLE
) -> AmbulanceSnapshot:
    return AmbulanceSnapshot(
        ambulance_id=ambulance_id,
        status=status,
        version=3,
        capabilities=frozenset({"ALS"}),
        location=GeoPoint(19.076, 72.8777),
        observed_at=NOW,
    )


def hospital(hospital_id: str = "hospital-1", *, free_units: int = 2) -> HospitalSnapshot:
    return HospitalSnapshot(
        hospital_id=hospital_id,
        operational_status=HospitalOperationalStatus.ACCEPTING,
        version=4,
        capabilities=frozenset({"TRAUMA_RECEIVING"}),
        capacities=(HospitalCapacity("BAY", total_units=free_units),),
        location=GeoPoint(19.10, 72.89),
        observed_at=NOW,
    )
