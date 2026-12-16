"""Exactly five bounded decision-agent implementations.

The workflow coordinator, safety policy, adapters, and human supervisors are
intentionally not exported as decision agents.
"""

from .allocation import JointResourceAllocationAgent
from .hospital import HospitalNegotiationReadinessAgent
from .intake import IntakeUncertaintyAgent
from .mobility import TwoLegMobilityAgent
from .traffic import TrafficPriorityCoordinationAgent

DECISION_AGENT_TYPES = (
    IntakeUncertaintyAgent,
    JointResourceAllocationAgent,
    HospitalNegotiationReadinessAgent,
    TwoLegMobilityAgent,
    TrafficPriorityCoordinationAgent,
)

__all__ = [
    "DECISION_AGENT_TYPES",
    "HospitalNegotiationReadinessAgent",
    "IntakeUncertaintyAgent",
    "JointResourceAllocationAgent",
    "TrafficPriorityCoordinationAgent",
    "TwoLegMobilityAgent",
]
