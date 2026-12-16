"""Two-leg route planning, activation, acknowledgement, and replan guards."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from ..common import (
    AuthorizationRequired,
    DomainValidationError,
    IllegalTransition,
    InvariantViolation,
    check_expected_version,
    require_nonempty,
    require_utc,
)
from .models import (
    RerouteAssessment,
    RerouteReason,
    RouteLeg,
    RoutePlan,
    RouteRequest,
    RouteResult,
    RouteStatus,
)

DEFAULT_DISCRETIONARY_REPLAN_INTERVAL = timedelta(seconds=20)


def build_route_plan(
    *,
    route_id: str,
    incident_id: str,
    assignment_id: str,
    leg: RouteLeg,
    version: int,
    request: RouteRequest,
    result: RouteResult,
) -> RoutePlan:
    if request.provider is not result.provider:
        raise InvariantViolation("route result came from an unrequested provider")
    if request.network_manifest_hash != result.network_manifest_hash:
        raise InvariantViolation("route request/result network manifests differ")
    return RoutePlan(
        route_id=route_id,
        incident_id=incident_id,
        assignment_id=assignment_id,
        leg=leg,
        version=version,
        provider=result.provider,
        origin=result.snapped_origin,
        destination=result.snapped_destination,
        geometry=result.geometry,
        distance_m=result.distance_m,
        duration_s=result.duration_s,
        edge_ids=result.edge_ids,
        network_manifest_hash=result.network_manifest_hash,
        computed_at=result.computed_at,
    )


@dataclass(frozen=True, slots=True)
class RouteActivationContext:
    expected_version: int
    assignment_authorized: bool
    pickup_confirmed: bool = False
    destination_accepted: bool = False
    manual_destination_override_authorized: bool = False


def activate_route(plan: RoutePlan, context: RouteActivationContext) -> RoutePlan:
    check_expected_version(plan.version, context.expected_version)
    if plan.status not in {RouteStatus.PREVIEW, RouteStatus.STALE}:
        raise IllegalTransition("only a preview/stale route can be activated")
    if not context.assignment_authorized:
        raise AuthorizationRequired("active assignment approval is required")
    if plan.leg is RouteLeg.TO_HOSPITAL:
        if not context.pickup_confirmed:
            raise AuthorizationRequired("crew pickup confirmation is required for leg B")
        if not (context.destination_accepted or context.manual_destination_override_authorized):
            raise AuthorizationRequired(
                "leg B requires an accepted destination or authorized manual override"
            )
    return replace(
        plan,
        status=RouteStatus.ACTIVE,
        version=plan.version + 1,
        driver_acknowledged=False,
        stale_reason=None,
    )


def acknowledge_route(plan: RoutePlan, *, expected_version: int, crew_actor_id: str) -> RoutePlan:
    check_expected_version(plan.version, expected_version)
    require_nonempty(crew_actor_id, "crew_actor_id")
    if plan.status is not RouteStatus.ACTIVE:
        raise IllegalTransition("only the active route can be acknowledged")
    return replace(plan, driver_acknowledged=True, version=plan.version + 1)


def mark_route_stale(plan: RoutePlan, *, expected_version: int, reason_code: str) -> RoutePlan:
    check_expected_version(plan.version, expected_version)
    if plan.status is RouteStatus.CANCELLED:
        raise IllegalTransition("a cancelled route cannot become stale")
    return replace(
        plan,
        status=RouteStatus.STALE,
        stale_reason=require_nonempty(reason_code, "reason_code"),
        version=plan.version + 1,
    )


def cancel_route(plan: RoutePlan, *, expected_version: int, human_authorized: bool) -> RoutePlan:
    check_expected_version(plan.version, expected_version)
    if not human_authorized:
        raise AuthorizationRequired("route cancellation requires authorized compensation")
    if plan.status is RouteStatus.CANCELLED:
        raise IllegalTransition("route is already cancelled")
    return replace(
        plan,
        status=RouteStatus.CANCELLED,
        stale_reason=None,
        version=plan.version + 1,
        driver_acknowledged=False,
    )


def assess_reroute(
    *,
    blocked_edge: bool = False,
    destination_changed: bool = False,
    off_route_m: float = 0.0,
    previous_eta_s: float | None = None,
    new_eta_s: float | None = None,
    last_planned_at: datetime,
    now: datetime,
    explicit_request: bool = False,
    off_route_threshold_m: float = 75.0,
    eta_fraction_threshold: float = 0.15,
    eta_absolute_threshold_s: float = 45.0,
    discretionary_interval: timedelta = DEFAULT_DISCRETIONARY_REPLAN_INTERVAL,
) -> RerouteAssessment:
    now = require_utc(now, "now")
    last_planned_at = require_utc(last_planned_at, "last_planned_at")
    if off_route_m < 0 or off_route_threshold_m <= 0:
        raise DomainValidationError("route distance thresholds are invalid")
    elapsed = now - last_planned_at
    if elapsed < timedelta(0):
        raise DomainValidationError("now cannot precede last_planned_at")
    if blocked_edge:
        return RerouteAssessment(True, RerouteReason.BLOCKED_EDGE, True)
    if destination_changed:
        return RerouteAssessment(True, RerouteReason.DESTINATION_CHANGED, True)
    if off_route_m > off_route_threshold_m:
        return RerouteAssessment(True, RerouteReason.OFF_ROUTE, True)
    if previous_eta_s is not None or new_eta_s is not None:
        if previous_eta_s is None or new_eta_s is None or previous_eta_s <= 0 or new_eta_s <= 0:
            raise DomainValidationError("both positive ETA values are required")
        degradation = new_eta_s - previous_eta_s
        if (
            degradation > eta_absolute_threshold_s
            and degradation / previous_eta_s > eta_fraction_threshold
            and elapsed >= discretionary_interval
        ):
            return RerouteAssessment(True, RerouteReason.ETA_DEGRADED, False)
    if explicit_request and elapsed >= discretionary_interval:
        return RerouteAssessment(True, RerouteReason.EXPLICIT_REQUEST, False)
    if elapsed >= discretionary_interval:
        return RerouteAssessment(True, RerouteReason.INTERVAL, False)
    return RerouteAssessment(False, RerouteReason.NONE, False)
