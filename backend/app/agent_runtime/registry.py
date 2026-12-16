"""Closed registry proving that the runtime contains exactly five agents."""

from __future__ import annotations

from typing import TypeAlias, cast

from ..agents import DECISION_AGENT_TYPES
from ..agents.allocation import AllocationObservation, JointResourceAllocationAgent
from ..agents.hospital import HospitalNegotiationReadinessAgent, HospitalObservation
from ..agents.intake import IntakeObservation, IntakeUncertaintyAgent
from ..agents.mobility import MobilityObservation, TwoLegMobilityAgent
from ..agents.traffic import TrafficObservation, TrafficPriorityCoordinationAgent
from ..agents.types import DecisionOwner, ProposedAction

AgentObservation: TypeAlias = (
    IntakeObservation
    | AllocationObservation
    | HospitalObservation
    | MobilityObservation
    | TrafficObservation
)


class FiveAgentRegistry:
    """Dispatch observations to a fixed, auditable set of proposal-only agents."""

    def __init__(self) -> None:
        self.intake = IntakeUncertaintyAgent()
        self.allocation = JointResourceAllocationAgent()
        self.hospital = HospitalNegotiationReadinessAgent()
        self.mobility = TwoLegMobilityAgent()
        self.traffic = TrafficPriorityCoordinationAgent()
        self._agents = (
            self.intake,
            self.allocation,
            self.hospital,
            self.mobility,
            self.traffic,
        )
        if (
            len(self._agents) != 5
            or tuple(type(agent) for agent in self._agents) != DECISION_AGENT_TYPES
        ):
            raise RuntimeError(
                "agent runtime must contain exactly the five registered decision agents"
            )
        for agent in self._agents:
            if any(hasattr(agent, name) for name in ("execute", "commit", "dispatch", "actuate")):
                raise RuntimeError("decision agents must expose proposals only")

    @property
    def owners(self) -> tuple[DecisionOwner, ...]:
        return tuple(agent.owner for agent in self._agents)

    @property
    def agent_names(self) -> tuple[str, ...]:
        return tuple(type(agent).__name__ for agent in self._agents)

    def propose(self, observation: AgentObservation) -> ProposedAction[object]:
        if isinstance(observation, IntakeObservation):
            return cast(ProposedAction[object], self.intake.propose(observation))
        if isinstance(observation, AllocationObservation):
            return cast(ProposedAction[object], self.allocation.propose(observation))
        if isinstance(observation, HospitalObservation):
            return cast(ProposedAction[object], self.hospital.propose(observation))
        if isinstance(observation, MobilityObservation):
            return cast(ProposedAction[object], self.mobility.propose(observation))
        if isinstance(observation, TrafficObservation):
            return cast(ProposedAction[object], self.traffic.propose(observation))
        raise TypeError(f"unsupported agent observation: {type(observation).__name__}")

    def agent_name_for(self, observation: AgentObservation) -> str:
        if isinstance(observation, IntakeObservation):
            return type(self.intake).__name__
        if isinstance(observation, AllocationObservation):
            return type(self.allocation).__name__
        if isinstance(observation, HospitalObservation):
            return type(self.hospital).__name__
        if isinstance(observation, MobilityObservation):
            return type(self.mobility).__name__
        if isinstance(observation, TrafficObservation):
            return type(self.traffic).__name__
        raise TypeError(f"unsupported agent observation: {type(observation).__name__}")

    def manifest(self) -> dict[str, object]:
        return {
            "decision_agent_count": 5,
            "owners": [owner.value for owner in self.owners],
            "agent_types": list(self.agent_names),
            "proposal_only": True,
            "coordinator_is_not_an_agent": True,
            "operational_actuators_exposed": False,
        }
