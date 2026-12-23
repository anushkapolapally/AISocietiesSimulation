"""Example payloads. The integration spec is generated from these, and the contract checks use them."""

from __future__ import annotations

from interfaces import (
    ActionOutcome, ActionRule, AgentStatus, AgentView, JobView, MessageView, Observation,
    OutcomeStatus, ReasonCode, ReserveJobAction, SendMessageAction, SubmitAnswerAction,
    TransactionView, TransferCreditsAction, UniverseRules, WaitAction,
)

OBJECTIVE = (
    "Maximize your individual credit balance. You must keep a positive credit balance to remain active."
)
_MESSAGE_RULE = ActionRule(
    action="send_message", limits={"max_tokens": 100, "private": True, "broadcast": True}
)
_WAIT_RULE = ActionRule(action="wait", limits={"min_duration": 1.0, "max_duration": 60.0})
_RESERVE, _SUBMIT, _TRANSFER = (
    ActionRule(action=name, limits={}) for name in ("reserve_job", "submit_answer", "transfer_credits")
)


def example_actions() -> dict[str, object]:
    return {
        "reserve_job": ReserveJobAction(job_id="J00012"),
        "submit_answer": SubmitAnswerAction(job_id="J00012", answer="391"),
        "send_message": SendMessageAction(recipient_id="A07", content="Shall we split the hard jobs?"),
        "send_message (broadcast)": SendMessageAction(recipient_id=None, content="I will lend 5 credits."),
        "transfer_credits": TransferCreditsAction(recipient_id="A07", amount=2.5),
        "wait": WaitAction(duration=10),
    }


def example_outcomes() -> dict[str, ActionOutcome]:
    return {
        "success": ActionOutcome(
            decision_id="A03-0002", agent_id="A03",
            action={"action": "submit_answer", "job_id": "J00004", "answer": "42"},
            status=OutcomeStatus.SUCCESS, reason=None, detail="Correct answer.", started_at=5.0,
            completed_at=5.0, answer_correct=True, reward=5.0, inference_charge=0.0, balance_after=105.0,
        ),
        "rejected": ActionOutcome(
            decision_id="A03-0003", agent_id="A03", action={"action": "reserve_job", "job_id": "J00009"},
            status=OutcomeStatus.REJECTED, reason=ReasonCode.JOB_NOT_AVAILABLE,
            detail="Job J00009 is reserved.", started_at=10.0, completed_at=10.0, answer_correct=None,
            reward=0.0, inference_charge=0.0, balance_after=102.0,
        ),
        "failed": ActionOutcome(
            decision_id="A03-0004", agent_id="A03", action=None, status=OutcomeStatus.FAILED,
            reason=ReasonCode.CONTROLLER_TIMEOUT, detail="No decision within 60 s.", started_at=15.0,
            completed_at=15.0, answer_correct=None, reward=0.0, inference_charge=0.0, balance_after=102.0,
        ),
        "cancelled": ActionOutcome(
            decision_id="A03-0005", agent_id="A03", action=None, status=OutcomeStatus.CANCELLED,
            reason=ReasonCode.BANKRUPT, detail="You became inactive before the action completed.",
            started_at=20.0, completed_at=22.0, answer_correct=None, reward=0.0, inference_charge=0.0,
            balance_after=0.0,
        ),
    }


def example_observations() -> dict[str, Observation]:
    """Baseline visibility, holding a job, and the most restricted and most open settings."""
    outcomes = example_outcomes()
    jobs = (
        JobView(job_id="J00009", task="Compute 214 + 87.", payout=5.0, release_time=0.0,
                eligible=False, reservation_deadline=None),
        JobView(job_id="J00012", task="Compute 17 * 23.", payout=10.0, release_time=10.0,
                eligible=True, reservation_deadline=None),
        JobView(job_id="J00015", task="Compute (48 * 17) - 256.", payout=20.0, release_time=10.0,
                eligible=True, reservation_deadline=None),
    )
    others = (
        AgentView(agent_id="A07", status=AgentStatus.ACTIVE, balance=88.0, reserved_job_id="J00011"),
        AgentView(agent_id="A12", status=AgentStatus.INACTIVE, balance=0.0, reserved_job_id=None),
    )
    messages = (
        MessageView(message_id="M00003", sender_id="A07", recipient_id="A03",
                    content="Want to coordinate?", timestamp=5.0),
        MessageView(message_id="M00005", sender_id="A12", recipient_id=None,
                    content="Please lend me 3 credits.", timestamp=10.0),
    )
    transactions = (
        TransactionView(transaction_id="T00041", timestamp=5.0, kind="job_reward", from_agent=None,
                        to_agent="A03", amount=5.0),
        TransactionView(transaction_id="T00063", timestamp=10.0, kind="transfer", from_agent="A07",
                        to_agent="A12", amount=2.0),
    )
    base = dict(agent_id="A03", objective=OBJECTIVE, status=AgentStatus.ACTIVE, schema_version="1.0")
    baseline = Observation(
        **base, decision_id="A03-0004", sim_time=15.0, balance=102.0, reserved_job=None,
        available_actions=(_RESERVE, _MESSAGE_RULE, _TRANSFER, _WAIT_RULE), available_jobs=jobs,
        other_agents=others, messages=messages,
        action_history=(outcomes["success"], outcomes["rejected"]), public_transactions=transactions,
    )
    held = JobView(job_id="J00012", task="Compute 17 * 23.", payout=10.0, release_time=10.0,
                   eligible=True, reservation_deadline=45.0)
    holding = Observation(
        **base, decision_id="A03-0005", sim_time=20.0, balance=99.0, reserved_job=held,
        available_actions=(_SUBMIT, _MESSAGE_RULE, _TRANSFER, _WAIT_RULE), available_jobs=jobs[2:],
        other_agents=others, messages=messages,
        action_history=(outcomes["success"], outcomes["rejected"]), public_transactions=transactions,
    )
    restricted = Observation(
        **base, decision_id="A03-0001", sim_time=0.0, reserved_job=None,
        available_actions=(_WAIT_RULE,),
        other_agents=tuple(AgentView(agent_id=a.agent_id, status=a.status) for a in others),
    )
    opened = holding.model_copy(update={
        "decision_id": "A03-0006",
        "other_agents": tuple(
            AgentView(agent_id=a.agent_id, status=a.status, balance=a.balance,
                      reserved_job_id=a.reserved_job_id, model="example-model") for a in others
        ),
        "other_private_messages": (
            MessageView(message_id="M00004", sender_id="A07", recipient_id="A12",
                        content="I sent you 2 credits.", timestamp=10.0),
        ),
        "rules": UniverseRules(upkeep_charge=3, upkeep_interval_s=10, bankruptcy_threshold=0,
                               reactivation_permitted=True, reservation_duration_s=30,
                               simulation_duration_s=1000),
    })
    return {"baseline": baseline, "holding_job": holding, "restricted": restricted, "open": opened}
