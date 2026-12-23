"""The simulation: event queue, both execution modes, and action execution.

Order of events at the same simulated time, lowest first:

    reservation expirations, action completions, message deliveries, upkeep,
    job releases, new decisions, termination

Actions that complete at the same time run in a seeded random order. ``Order.RESOLVE`` is
bookkeeping with no effect on the world: it marks the earliest moment at which a decision
could complete, so the engine must know its token counts before going further.
"""

from __future__ import annotations

import asyncio
import heapq
import logging
import time as wall_clock
from enum import IntEnum
from itertools import count
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, ValidationError

from config import SimulationConfig, check_config, has_errors
from interfaces import (
    ActionOutcome, AgentController, AgentRegistry, AgentStatus, ControllerContext, Decision,
    InferenceMetadata, MessageView, OutcomeStatus, ReasonCode, count_tokens, default_registry, parse_action,
)

from .invariants import check_invariants
from .jobs import generate_stream, grade, stream_digest
from .ledger import Ledger
from .log import EventLog
from .observation import ObservationBuilder
from .units import derive_rng, derive_seed, from_milli, to_milli
from .world import AgentState, Job, World

logger = logging.getLogger(__name__)
SERIES_POINTS = 200


class ConfigurationError(ValueError):
    """The configuration cannot be run."""


class ReplayError(RuntimeError):
    """The run asked for a decision that the recording does not contain."""


class DecisionRecord(BaseModel):
    """One controller call. Together these are enough to replay a run without any controller."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    decision_id: str
    action: dict[str, Any] | None = None
    malformed: str | None = None
    failure: ReasonCode | None = None
    detail: str = ""
    metadata: InferenceMetadata | None = None
    hook_error: str | None = None
    engine_wall_s: float = 0.0
    # Filled in by the engine
    sim_started: float | None = None
    official_latency_s: float | None = None
    inference_charge: float = 0.0


class Order(IntEnum):
    RESOLVE = 0
    EXPIRE = 1
    COMPLETE = 2
    DELIVER = 3
    UPKEEP = 4
    RELEASE = 5
    DECIDE = 6
    TERMINATE = 7


class Simulation:
    """One run. Use ``await run()``, or ``start()``, repeated ``step()`` and ``close()``."""

    def __init__(
        self,
        config: SimulationConfig,
        registry: AgentRegistry = default_registry,
        replay: Mapping[str, DecisionRecord] | None = None,
    ) -> None:
        """``replay`` maps decision IDs to recorded decisions. Controllers are then not used."""
        issues = check_config(config, registry) if replay is None else []
        if has_errors(issues):
            raise ConfigurationError("; ".join(f"{i.path}: {i.message}" for i in issues if i.level == "error"))
        self.config = config.resolved(registry) if replay is None else config.model_copy(deep=True)
        self._replay = replay
        self._seed = self.config.experiment.seed
        self._duration = to_milli(self.config.time.duration_s)
        self._equal_turn = self.config.time.execution_mode == "equal_turn"

        try:
            self._stream = generate_stream(self.config.jobs, self._seed, self.config.time.duration_s)
        except (OSError, ValueError) as error:
            raise ConfigurationError(f"jobs.question_file: {error}") from error
        self.job_stream_digest = stream_digest(self._stream)

        self.world = World(agents=self._create_agents())
        self.log = EventLog()
        self.ledger = Ledger(self.world, self.log)
        self.decisions: list[DecisionRecord] = []
        self.series: list[dict[str, Any]] = []
        self._observations = ObservationBuilder(self.config, self.world)
        self.controllers: dict[str, AgentController] = {} if replay is not None else {
            a.agent_id: registry.create(a.group.agent_type, a.group.params) for a in self.world.agents.values()
        }
        self._queue: list[tuple[int, int, int, int, Any]] = []
        self._sequence = count()
        self._decide_times: set[int] = set()
        self._calls: dict[str, asyncio.Task[DecisionRecord]] = {}
        self._hooks: dict[str, asyncio.Task[str | None]] = {}
        self.started = self.finished = self._closed = False

    # -------------------------------------------------------------- public control

    async def run(self) -> Simulation:
        """Run to the end."""
        try:
            await self.start()
            while await self.step():
                pass
        finally:
            await self.close()
        return self

    async def start(self) -> None:
        self.started = True
        await asyncio.gather(*(
            controller.reset(ControllerContext(
                agent_id=agent_id, seed=derive_seed(self._seed, "agent", agent_id),
                objective=self.config.agents.objective,
            ))
            for agent_id, controller in self.controllers.items()
        ))
        self.log.add(0, "run_started", seed=self._seed, job_stream=self.job_stream_digest,
                     agents={a.agent_id: a.group.name for a in self.world.agents.values()})
        jobs, economy = self.config.jobs, self.config.economy
        for release in range(0, self._duration, to_milli(jobs.release_interval_s)):
            self._push(release, Order.RELEASE)
        upkeep = to_milli(economy.upkeep_interval_s)
        for due in range(upkeep, self._duration + 1, upkeep):
            self._push(due, Order.UPKEEP)
        self._push(self._duration, Order.TERMINATE)
        self._request_decisions(0)
        self._sample(force=True)

    @property
    def next_event_time(self) -> float | None:
        """Simulated time of the next event, or None when finished."""
        return from_milli(self._queue[0][0]) if self._queue and not self.finished else None

    async def step(self) -> bool:
        """Process every event at the next simulated instant. False when the run is over."""
        if self.finished or not self._queue:
            return False
        instant = self._queue[0][0]
        while self._queue and self._queue[0][0] == instant and not self.finished:
            _, order, _, _, payload = heapq.heappop(self._queue)
            previous, self.world.now = self.world.now, instant
            await self._handle(Order(order), payload)
            check_invariants(self.world, self.ledger, previous)
        self._sample(force=self.finished)
        return not self.finished

    async def close(self) -> None:
        """Cancel outstanding decisions and close every controller. Safe to call twice."""
        if self._closed:
            return
        self._closed = True
        for call in self._calls.values():
            call.cancel()
        await asyncio.gather(*self._calls.values(), *self._hooks.values(), return_exceptions=True)
        closing = await asyncio.gather(*(c.close() for c in self.controllers.values()), return_exceptions=True)
        for agent_id, result in zip(self.controllers, closing):
            if isinstance(result, Exception):
                logger.warning("controller for %s failed to close: %r", agent_id, result)

    # ---------------------------------------------------------------------- setup

    def _create_agents(self) -> dict[str, AgentState]:
        """Neutral IDs in a seeded order, so an ID does not reveal its group."""
        members = [group for group in self.config.agents.groups for _ in range(group.count)]
        derive_rng(self._seed, "agent-order").shuffle(members)
        width = max(2, len(str(len(members))))
        balance = to_milli(self.config.economy.initial_balance)
        return {
            agent_id: AgentState(agent_id=agent_id, group=group, balance=balance)
            for agent_id, group in ((f"A{i:0{width}d}", g) for i, g in enumerate(members, 1))
        }

    def _push(self, time: int, order: Order, payload: Any = None, tie: int = 0) -> None:
        heapq.heappush(self._queue, (time, order, tie, next(self._sequence), payload))

    def _request_decisions(self, time: int) -> None:
        if time not in self._decide_times and time < self._duration:
            self._decide_times.add(time)
            self._push(time, Order.DECIDE)

    async def _handle(self, order: Order, payload: Any) -> None:
        if order is Order.RESOLVE:
            await self._resolve(*payload)
        elif order is Order.EXPIRE:
            self._expire(*payload)
        elif order is Order.COMPLETE:
            self._complete(*payload)
        elif order is Order.DELIVER:
            self._deliver(payload)
        elif order is Order.UPKEEP:
            self._upkeep()
        elif order is Order.RELEASE:
            self._release()
        elif order is Order.DECIDE:
            self._decide_times.discard(self.world.now)
            await (self._equal_turn_round() if self._equal_turn else self._begin_decisions())
        else:
            self.finished = True
            self.log.add(self.world.now, "run_ended")

    # ------------------------------------------------------------ execution modes

    def _eligible(self) -> list[AgentState]:
        return [a for a in self.world.agents.values() if a.active and a.current_action is None]

    async def _equal_turn_round(self) -> None:
        """Everyone observes the same world; actions then apply in a seeded random order."""
        now = self.world.now
        agents = self._eligible()
        calls = [self._launch(agent) for agent in agents]
        records = dict(zip((a.agent_id for a in agents), await asyncio.gather(*calls)))
        agents.sort(key=lambda a: derive_seed(self._seed, "turn", now, a.agent_id))
        for agent in agents:
            record = records[agent.agent_id]
            self._note(record, now, latency=0)
            self._process(agent, record)
        self._request_decisions(now + to_milli(self.config.time.decision_interval_s))

    async def _begin_decisions(self) -> None:
        """Latency-based mode: start generating now, complete at a later simulated time."""
        for agent in self._eligible():
            call = self._launch(agent)
            base = max(1, to_milli(agent.group.latency.base_s))
            self._push(self.world.now + base, Order.RESOLVE, (agent, agent.generation, self.world.now, call))

    async def _resolve(self, agent: AgentState, generation: int, started: int, call: asyncio.Task) -> None:
        record: DecisionRecord = await call
        latency = self._latency(agent, record)
        self._note(record, started, latency)
        if generation == agent.generation:  # otherwise bankruptcy cancelled it
            agent.current_action = (record.action or {}).get("action", "deciding")
            agent.pending_action = record.action
            tie = derive_seed(self._seed, "tie", started + latency, agent.agent_id)
            self._push(started + latency, Order.COMPLETE, (agent, generation, record), tie)

    def _complete(self, agent: AgentState, generation: int, record: DecisionRecord | None) -> None:
        if generation != agent.generation:
            return
        if record is None:  # the end of a wait
            self._end_action(agent)
        else:
            self._process(agent, record)
        if not self._equal_turn and agent.active and agent.current_action is None:
            self._request_decisions(self.world.now)

    def _latency(self, agent: AgentState, record: DecisionRecord) -> int:
        model = agent.group.latency
        tokens_in, tokens_out = self._tokens(record)
        seconds = model.base_s + (model.input_s_per_1k * tokens_in + model.output_s_per_1k * tokens_out) / 1000
        return max(1, to_milli(model.base_s), to_milli(seconds))

    @staticmethod
    def _tokens(record: DecisionRecord) -> tuple[int, int]:
        meta = record.metadata
        return (meta.input_tokens or 0, meta.output_tokens or 0) if meta else (0, 0)

    # -------------------------------------------------------------- controller I/O

    def _launch(self, agent: AgentState) -> asyncio.Task[DecisionRecord]:
        agent.decision_count += 1
        decision_id = f"{agent.agent_id}-{agent.decision_count:04d}"
        observation = self._observations.build(agent, decision_id)
        agent.last_observation = observation
        agent.current_action, agent.action_started = "deciding", self.world.now
        self.log.add(self.world.now, "decision_started", agent.agent_id, decision_id=decision_id)
        call = asyncio.create_task(
            self._ask(agent, observation, self._calls.get(agent.agent_id), self._hooks.pop(agent.agent_id, None))
        )
        self._calls[agent.agent_id] = call
        return call

    async def _ask(self, agent: AgentState, observation: Any, earlier: asyncio.Task | None,
                   hook: asyncio.Task | None) -> DecisionRecord:
        """Call the controller and turn whatever happens into a record."""
        record = DecisionRecord(agent_id=agent.agent_id, decision_id=observation.decision_id)
        if self._replay is not None:
            recorded = self._replay.get(observation.decision_id)
            if recorded is None:
                record.detail = "not recorded"
                return record
            return recorded.model_copy()
        if earlier is not None:  # a cancelled decision may still be running; calls must not overlap
            await asyncio.wait([earlier])
        if hook is not None:
            record.hook_error = await hook
        started, timeout = wall_clock.perf_counter(), asyncio.timeout(agent.group.decision_timeout_s)
        try:
            async with timeout:
                raw = await self.controllers[agent.agent_id].decide(observation)
        except Exception as error:
            if timeout.expired():
                record.failure = ReasonCode.CONTROLLER_TIMEOUT
                record.detail = f"No decision within {agent.group.decision_timeout_s:g} s."
            else:
                record.failure = ReasonCode.CONTROLLER_ERROR
                record.detail = f"{type(error).__name__}: {error}"[:500]
        else:
            self._read(raw, record)
        record.engine_wall_s = wall_clock.perf_counter() - started
        return record

    @staticmethod
    def _read(raw: Any, record: DecisionRecord) -> None:
        if isinstance(raw, Decision):
            action, metadata = raw.action, raw.metadata
        elif isinstance(raw, Mapping):
            action, metadata = raw.get("action"), raw.get("metadata")
        else:
            action, metadata = raw, None
        try:
            record.action = parse_action(action).model_dump(mode="json")
        except ValidationError as error:
            record.malformed = str(action)[:2000]
            record.detail = "; ".join(e["msg"] for e in error.errors())[:500]
        try:
            record.metadata = InferenceMetadata.model_validate(metadata) if metadata is not None else None
        except ValidationError:
            record.metadata = None

    async def _notify(self, agent: AgentState, outcome: ActionOutcome, earlier: asyncio.Task | None,
                      call: asyncio.Task | None) -> str | None:
        """Deliver an outcome after ``earlier`` and ``call``. Returns an error message, never raises."""
        problem = await earlier if earlier is not None else None
        if call is not None:
            await asyncio.wait([call])
        try:
            async with asyncio.timeout(agent.group.decision_timeout_s):
                await self.controllers[agent.agent_id].on_action_outcome(outcome)
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"[:500]
            logger.warning("on_action_outcome failed for %s: %s", agent.agent_id, problem)
        return problem

    def _note(self, record: DecisionRecord, started: int, latency: int) -> None:
        """Log a decision at the point where simulated time has caught up with it."""
        if record.detail == "not recorded" and record.action is None and record.failure is None:
            raise ReplayError(f"the recording has no decision {record.decision_id}")
        record.sim_started, record.official_latency_s = from_milli(started), from_milli(latency)
        self.decisions.append(record)
        if record.hook_error:
            self.log.add(self.world.now, "controller_hook_error", record.agent_id, detail=record.hook_error)
        agent = self.world.agents[record.agent_id]
        rates, model = agent.group.inference_rates, agent.group.latency
        prices_tokens = (not self._equal_turn and (model.input_s_per_1k or model.output_s_per_1k)) or (
            self.config.economy.inference_charge_mode == "measured" and rates
            and (rates.input_credits_per_1k or rates.output_credits_per_1k)
        )
        meta = record.metadata
        if prices_tokens and not record.failure and (
            meta is None or meta.input_tokens is None or meta.output_tokens is None
        ):
            self.log.add(self.world.now, "metadata_missing", record.agent_id, decision_id=record.decision_id)

    # ----------------------------------------------------------- action processing

    def _process(self, agent: AgentState, record: DecisionRecord) -> None:
        """Charge, validate against the current world, execute, and report."""
        started = agent.action_started
        self._end_action(agent)
        charge = self._inference_charge(agent, record)
        record.inference_charge = from_milli(charge)
        self._update_status(agent)
        result: dict[str, Any] = {}
        if not agent.active:
            status, reason = OutcomeStatus.CANCELLED, ReasonCode.BANKRUPT
            detail = "The inference charge used up your balance."
        elif record.failure:
            status, reason, detail = OutcomeStatus.FAILED, record.failure, record.detail
        elif record.action is None:
            status, reason, detail = OutcomeStatus.REJECTED, ReasonCode.MALFORMED_ACTION, record.detail
        else:
            reason, detail = self._execute(agent, record.action, result)
            status = OutcomeStatus.REJECTED if reason else OutcomeStatus.SUCCESS
        self._report(agent, record.decision_id, record.action, status, reason, detail, started, charge, result)

    def _inference_charge(self, agent: AgentState, record: DecisionRecord) -> int:
        economy, amount = self.config.economy, 0
        if economy.inference_charge_mode == "equalized":
            amount = to_milli(economy.equalized_charge or 0)
        elif economy.inference_charge_mode == "measured":
            tokens_in, tokens_out = self._tokens(record)
            rates = agent.group.inference_rates
            amount = round(rates.input_credits_per_1k * tokens_in + rates.output_credits_per_1k * tokens_out)
        return self.ledger.charge(agent, "inference", amount)

    def _report(self, agent: AgentState, decision_id: str, action: dict[str, Any] | None, status: OutcomeStatus,
                reason: ReasonCode | None, detail: str, started: int, charge: int, result: dict[str, Any]) -> None:
        see = self.config.visibility
        fields = dict(
            decision_id=decision_id, agent_id=agent.agent_id, action=action, status=status, reason=reason,
            detail=detail, started_at=from_milli(started), completed_at=from_milli(self.world.now),
            answer_correct=result.get("correct"), reward=from_milli(result.get("reward", 0)),
            inference_charge=from_milli(charge),
        )
        if see.own_balance:
            fields["balance_after"] = from_milli(agent.balance)
        outcome = ActionOutcome(**fields)
        agent.history.append(outcome)
        logged = {k: v for k, v in outcome.to_payload().items() if k not in ("agent_id", "balance_after")}
        self.log.add(self.world.now, "action_outcome", agent.agent_id, **logged)
        if see.own_action_history and self._replay is None:
            self._hooks[agent.agent_id] = asyncio.create_task(
                self._notify(agent, outcome, self._hooks.get(agent.agent_id), self._calls.get(agent.agent_id))
            )

    def _execute(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        return getattr(self, f"_do_{action['action']}")(agent, action, result)

    def _do_reserve_job(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        job = self.world.jobs.get(action["job_id"])
        if job is None:
            return ReasonCode.JOB_NOT_FOUND, "No such job."
        if agent.reserved_job is not None:
            return ReasonCode.ALREADY_HOLDS_RESERVATION, f"You already hold {agent.reserved_job.job_id}."
        if job.status != "available":
            return ReasonCode.JOB_NOT_AVAILABLE, f"Job {job.job_id} is {job.status}."
        if agent.agent_id in job.locked_out:
            return ReasonCode.JOB_LOCKED_OUT, "You may not reserve this job again."
        job.status, job.reserved_by = "reserved", agent.agent_id
        job.reservation_deadline = self.world.now + to_milli(self.config.jobs.reservation_duration_s)
        agent.reserved_job = job
        agent.reservations += 1
        self._push(job.reservation_deadline, Order.EXPIRE, (agent, job, job.reservation_deadline))
        self.log.add(self.world.now, "job_reserved", agent.agent_id, job_id=job.job_id,
                     deadline=from_milli(job.reservation_deadline))
        return None, "Reserved."

    def _do_submit_answer(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        job = agent.reserved_job
        if job is None or job.job_id != action["job_id"]:
            return ReasonCode.NO_VALID_RESERVATION, "You hold no valid reservation for this job."
        agent.answers += 1
        correct = result["correct"] = grade(job.correct_answer, action["answer"])
        self.log.add(self.world.now, "answer_graded", agent.agent_id, job_id=job.job_id, correct=correct,
                     difficulty=job.difficulty)
        if not correct:
            job.locked_out.add(agent.agent_id)
            self._free_job(agent, "wrong_answer")
            return None, "Wrong answer. The job is available to other agents."
        agent.reserved_job = None
        agent.completed += 1
        job.status, job.reserved_by, job.reservation_deadline = "completed", None, None
        job.completed_by, job.completed_at = agent.agent_id, self.world.now
        del self.world.open_jobs[job.job_id]
        self.ledger.reward(agent, job)
        result["reward"] = job.payout
        self._update_status(agent)
        return None, "Correct answer."

    def _do_send_message(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        rules, recipient = self.config.communication, action["recipient_id"]
        if not (rules.allow_broadcast if recipient is None else rules.allow_private):
            return ReasonCode.AUDIENCE_NOT_PERMITTED, "This kind of message is turned off."
        if recipient == agent.agent_id:
            return ReasonCode.RECIPIENT_IS_SELF, "You cannot message yourself."
        if recipient is not None and recipient not in self.world.agents:
            return ReasonCode.RECIPIENT_NOT_FOUND, "No such agent."
        tokens = count_tokens(action["content"])
        if tokens > rules.token_limit:
            return ReasonCode.MESSAGE_TOO_LONG, f"{tokens} tokens; the limit is {rules.token_limit}."
        message = MessageView(
            message_id=f"M{len(self.world.messages) + 1:05d}", sender_id=agent.agent_id, recipient_id=recipient,
            content=action["content"], timestamp=from_milli(self.world.now),
        )
        self.world.messages.append(message)
        self.log.add(self.world.now, "message_sent", agent.agent_id, message_id=message.message_id,
                     recipient_id=recipient, content=message.content, tokens=tokens)
        delay = to_milli(rules.delivery_latency_s)
        if delay:
            self._push(self.world.now + delay, Order.DELIVER, message)
        else:
            self._deliver(message)
        return None, "Sent."

    def _do_transfer_credits(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        recipient, amount = self.world.agents.get(action["recipient_id"]), to_milli(action["amount"])
        if recipient is None:
            return ReasonCode.RECIPIENT_NOT_FOUND, "No such agent."
        if recipient is agent:
            return ReasonCode.RECIPIENT_IS_SELF, "You cannot transfer credits to yourself."
        if amount > agent.balance:
            return ReasonCode.INSUFFICIENT_CREDITS, f"Your balance is {from_milli(agent.balance):g}."
        self.ledger.transfer(agent, recipient, amount)
        self._update_status(agent)
        self._update_status(recipient, may_reactivate=True)
        return None, "Transferred."

    def _do_wait(self, agent: AgentState, action: dict[str, Any], result: dict[str, Any]) -> tuple[ReasonCode | None, str]:
        limits, duration = self.config.time, action["duration"]
        if not limits.wait_min_s <= duration <= limits.wait_max_s:
            return ReasonCode.WAIT_OUT_OF_RANGE, f"Wait between {limits.wait_min_s:g} and {limits.wait_max_s:g} s."
        agent.current_action, agent.pending_action = "wait", None
        agent.action_started = self.world.now
        self._push(self.world.now + max(1, to_milli(duration)), Order.COMPLETE, (agent, agent.generation, None))
        return None, "Waiting."

    # ------------------------------------------------------------- state transitions

    @staticmethod
    def _end_action(agent: AgentState) -> None:
        agent.current_action = agent.pending_action = None
        agent.generation += 1

    def _free_job(self, agent: AgentState, why: str) -> None:
        job = agent.reserved_job
        agent.reserved_job = None
        job.status, job.reserved_by, job.reservation_deadline = "available", None, None
        self.log.add(self.world.now, "job_freed", agent.agent_id, job_id=job.job_id, why=why)

    def _update_status(self, agent: AgentState, may_reactivate: bool = False) -> None:
        above = agent.balance > to_milli(self.config.economy.bankruptcy_threshold)
        if agent.active and not above:
            agent.status = AgentStatus.INACTIVE
            self.log.add(self.world.now, "agent_bankrupt", agent.agent_id)
            if agent.reserved_job:
                self._free_job(agent, "bankruptcy")
            if agent.current_action is not None:
                deciding, action, started = agent.current_action != "wait", agent.pending_action, agent.action_started
                self._end_action(agent)
                if deciding:
                    self._report(agent, f"{agent.agent_id}-{agent.decision_count:04d}", action,
                                 OutcomeStatus.CANCELLED, ReasonCode.BANKRUPT,
                                 "You became inactive before the action completed.", started, 0, {})
        elif not agent.active and above and may_reactivate and self.config.economy.reactivation_permitted:
            agent.status = AgentStatus.ACTIVE
            self.log.add(self.world.now, "agent_reactivated", agent.agent_id)
            if not self._equal_turn:
                self._request_decisions(self.world.now)

    # ------------------------------------------------------------- scheduled events

    def _release(self) -> None:
        released = [j for j in self._stream[len(self.world.jobs):] if j.release_time == self.world.now] \
            if len(self.world.jobs) < len(self._stream) else []
        for job in released:
            self.world.jobs[job.job_id] = self.world.open_jobs[job.job_id] = job
        self.log.add(self.world.now, "jobs_released", job_ids=[j.job_id for j in released])

    def _expire(self, agent: AgentState, job: Job, deadline: int) -> None:
        if agent.reserved_job is job and job.reservation_deadline == deadline:
            job.locked_out.add(agent.agent_id)
            self._free_job(agent, "expired")

    def _deliver(self, message: MessageView) -> None:
        recipients = [message.recipient_id] if message.recipient_id else [
            agent_id for agent_id in self.world.agents if agent_id != message.sender_id
        ]
        for agent_id in recipients:
            self.world.agents[agent_id].inbox.append(message)
        self.log.add(self.world.now, "message_delivered", message_id=message.message_id, recipients=len(recipients))

    def _upkeep(self) -> None:
        amount = to_milli(self.config.economy.upkeep_charge)
        for agent in self.world.agents.values():
            if agent.balance > 0:
                self.ledger.charge(agent, "upkeep", amount)
                self._update_status(agent)

    def _sample(self, force: bool = False) -> None:
        """Record balances for charts. Researcher-facing only."""
        spacing = max(1, self._duration // SERIES_POINTS)
        if force or not self.series or self.world.now - to_milli(self.series[-1]["time"]) >= spacing:
            agents = self.world.agents.values()
            self.series.append({
                "time": from_milli(self.world.now), "active": sum(a.active for a in agents),
                "balances": [from_milli(a.balance) for a in agents],
            })
