# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""The pipeline step that answers a question with one ReAct episode.

It hands a query to ``format_and_respond`` in the shape that node reads, ends
the run itself with a KumoRFM prediction's response, or hands off to
``unconstructable_sql_response`` when the episode ends without an answer.
"""

from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any, Dict

from langchain_core.messages import AIMessage

from auto_ontology.dal.session import is_local
from auto_ontology.retrieval.text_to_sql import governed
from auto_ontology.retrieval.text_to_sql.react import enforcement, sql_review
from auto_ontology.dal.sql_attribute_reviews import incompatible_reviewed_sql
from auto_ontology.infra.feature_flags import (
    SLACK_CONVERSATION_ENABLED_KEY,
    is_flag_enabled,
)
from auto_ontology.retrieval.text_to_sql.base import BaseAgent, record_thought
from auto_ontology.retrieval.text_to_sql.models import (
    SQLGenerationModel,
    is_placeholder_string,
)
from auto_ontology.retrieval.text_to_sql.react import evidence_conflict
from auto_ontology.retrieval.text_to_sql.react.answer_synthesis import (
    local_result_answer,
    synthesize_answer,
)
from auto_ontology.retrieval.text_to_sql.react.config import answer_synthesis_enabled
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext
from auto_ontology.retrieval.text_to_sql.react.loop import run_episode
from auto_ontology.retrieval.text_to_sql.react.mode import ToolName, episode_mode
from auto_ontology.retrieval.text_to_sql.react.provenance import custom_analyses_used
from auto_ontology.retrieval.text_to_sql.react.run_sql import connector_for
from auto_ontology.retrieval.text_to_sql.state import (
    AgentState,
    get_question_for_processing,
    resolve_sources,
    get_standalone_question,
)

STEP_NAME = "react_sql_agent"

_UNANSWERED = (
    "I couldn't write a query that answers this question from the data I could "
    "find. Try rephrasing it, or name the table or measure you mean."
)

_NO_ASSUMPTIONS = "No assumptions were needed beyond what the question states."
_SNAPSHOT = (
    "The SQL reads no table: it states what an earlier query found in the "
    "current data and does not recompute the answer when the data changes."
)


def _tool_thought(call: dict[str, Any]) -> str:
    args = call.get("args") or {}
    name = call.get("name")
    if name == ToolName.RETRIEVE and args.get("purpose") == "information":
        return f"Looking up the catalog: {args.get('query') or 'everything'}"
    if name == ToolName.RETRIEVE and args.get("purpose") == "conversation":
        return f"Looking through past conversations: {args.get('query', '')}"
    if name == ToolName.RETRIEVE:
        return f"Searching for: {args.get('query', '')}"
    if name == ToolName.READ_TURN:
        return f"Reading turn {args.get('turn', '')} of {args.get('conversation', '')}."
    if name == ToolName.SUBJECTS:
        return "Listing what the past conversations are about."
    if name == ToolName.OUTLINE:
        return "Outlining the past conversations in order."
    if name == ToolName.NOTES:
        return "Reading notes on the past conversations."
    if name == ToolName.RUN_SQL and str(args.get("final")).lower() != "true":
        return "Running a query to check the data."
    if name == ToolName.PREDICT:
        return "Predicting with KumoRFM."
    if name == ToolName.GREP:
        return f"Searching a saved result for: {args.get('pattern', '')}"
    if name == ToolName.SUBMIT and not str(args.get("sql") or "").strip():
        return "Answering from what is recorded, without a query."
    return "Submitting the final query."


def tables_in_database(tables: list[dict], database_name: str) -> list[dict]:
    """*tables* of *database_name*, ignoring case as routing does, plus untagged ones."""
    wanted = database_name.casefold()
    return [
        t
        for t in tables
        if not t.get("database_name") or str(t["database_name"]).casefold() == wanted
    ]


def _needs_query(question: str) -> bool:
    """A catalog lookup cannot establish a count or ranking of source rows."""
    if re.search(
        r"\b(?:tables?|schemas?|columns?|definitions?|glossary|conversations?)\b",
        question,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"\b(?:how (?:many|much)|(?:which|what|who)\b[^?]*?\b(?:most|least|fewest|highest|lowest)|"
            r"(?:show|list|give|calculate|find)\b[^?]*?\b(?:top|bottom|total|count|average))\b",
            question,
            re.I,
        )
    )


class ReactSQLAgent(BaseAgent):
    """Answer the question by letting the model search, query and submit."""

    def __init__(self) -> None:
        super().__init__("react_sql_agent", failure_decision="unconstructable")

    def validate_input(self, state: AgentState) -> bool:
        # Connectors only when there is querying to do. An episode that answers
        # from the catalog or from past conversations needs no warehouse, which
        # is the only way a database that holds transcripts and no tables can
        # be asked anything at all.
        if not state.get("initial_question"):
            return False
        return (
            bool(state.get("connectors")) or not resolve_sources(state)["calculation"]
        )

    def execute(self, state: AgentState) -> Dict[str, Any]:
        if governed.enabled():
            governed_result = governed.answer_question(state, STEP_NAME)
            if governed_result is not None:
                return governed_result

        path_state = dict(state.get("path_state") or {})
        sources = resolve_sources(state)
        generator = state.get("reasoning_llm") or state["llm"]
        ctx = ToolContext(
            review=sql_review.Review(generator)
            if is_local() and sources["calculation"]
            else None,
            connectors=list(state.get("connectors") or []),
            user_id=state.get("user_id"),
            database_name=path_state.get("target_db"),
            database_chosen=path_state.get(
                "target_db_chosen", bool(path_state.get("target_db"))
            ),
            memory_owner=state.get("memory_owner"),
            numeric_type_alignment=bool(state.get("numeric_type_alignment")),
            slack_memory=sources["conversation"]
            and is_flag_enabled(SLACK_CONVERSATION_ENABLED_KEY),
            calculation_answers=sources["calculation"],
            information_answers=sources["information"],
            conversation_answers=sources["conversation"],
            question=get_standalone_question(state),
            evidence=state.get("evidence") or "",
            prediction_llm=state.get("llm"),
            custom_prompts=state.get("custom_prompts") or "",
            incompatible_reviewed_sql=incompatible_reviewed_sql,
        )
        connector = connector_for(ctx)
        # Respect connector budgets, including for reviewed calculations.
        cost_status = getattr(connector, "cost_status", None)
        if callable(cost_status):
            ctx.cost_status = cost_status
        can_run_queries = getattr(connector, "can_run_queries", None)
        if callable(can_run_queries):
            ctx.can_run_queries = can_run_queries
        dialect = getattr(connector, "dialect", None)
        result = run_episode(
            generator,
            ctx,
            question=get_question_for_processing(state),
            evidence=state.get("evidence"),
            dialect=dialect,
            mode=episode_mode(state.get("prediction_override")),
            custom_prompts=state.get("custom_prompts"),
            sql_examples=state.get("sql_examples"),
            value_anchors=state.get("value_anchors"),
            shorten_answer=bool(state.get("shorten_answer")),
        )

        for step in result.trajectory:
            for call in step.get("tool_calls") or []:
                record_thought(path_state, STEP_NAME, _tool_thought(call))
        path_state["react_trajectory"] = result.trajectory
        path_state["react_end_reason"] = result.reason
        # What the answer said it rests on, sorted against what was shown.
        # Beside the trajectory rather than in it: the trajectory is what the
        # model saw, and this is what was made of it afterwards. Cleared first:
        # path_state arrives from the turn before, and its record is not this one's.
        path_state.pop("react_citations", None)
        path_state.pop("react_unread_refused", None)
        if ctx.citations is not None:
            path_state["react_citations"] = asdict(ctx.citations)
        if ctx.unread_refused:
            path_state["react_unread_refused"] = list(ctx.unread_refused)
        path_state["relevant_tables"] = list(ctx.seen_tables.values())

        if result.prediction is not None:
            response = result.prediction.response
            markdown = str(response.get("response") or "")
            path_state["formatted_response"] = markdown
            # A prediction runs no SQL, so saved analyses stop at "retrieved".
            response = {
                **response,
                "custom_analyses_used": custom_analyses_used(ctx, None, dialect),
            }
            path_state["final_response"] = response
            if not result.prediction.answered:
                path_state["target_db"] = None
            elif result.prediction.database:
                path_state["target_db"] = result.prediction.database
            return {
                "decision": "predicted",
                "messages": list(state.get("messages") or [])
                + [AIMessage(content=markdown)],
                "path_state": path_state,
            }

        submission = result.submission
        path_state["sql_is_snapshot"] = bool(submission and submission.snapshot)
        if submission is None:
            self.logger.info("ReAct episode ended without an answer: %s", result.reason)
            path_state["unconstructable_explanation"] = (
                enforcement.feedback(ctx)
                or (ctx.review.message if ctx.review else "")
                or (ctx.join_issue.message if ctx.join_issue else "")
                or ctx.prediction_refusal
                or _UNANSWERED
            )
            path_state["custom_analyses_used"] = custom_analyses_used(
                ctx, None, dialect
            )
            return {"decision": "unconstructable", "path_state": path_state}

        if submission.db_response is None:
            if is_local() and ctx.calculation_answers and _needs_query(ctx.question):
                # Catalog retrieval can miss a table, particularly when its
                # name is opaque. That cannot prove the data is absent.
                path_state["unconstructable_explanation"] = (
                    "I couldn't verify this calculation. No query ran against the source. "
                    "Which tables and columns should I use?"
                )
                return {"decision": "unconstructable", "path_state": path_state}
            # Catalog lookups use the sole connector's scope. Conversation
            # memory can span other databases, so a mixed or recalled answer
            # must not be filed under that default.
            catalog_only = (
                ctx.information_retrieved
                and not ctx.conversation_retrieved
                and len(ctx.connectors) == 1
                and ctx.database_name
                == getattr(ctx.connectors[0], "database_name", None)
            )
            if not ctx.database_chosen and not catalog_only:
                path_state["target_db"] = None
            path_state["formatted_response"] = submission.response
            path_state["final_response"] = {
                "response": submission.response,
                "sql_code": "",
                "sql_columns": [],
                "custom_analyses_used": custom_analyses_used(ctx, None, dialect),
                "sql_response_from_db": None,
            }
            return {
                "decision": "information_answer",
                "messages": list(state.get("messages") or [])
                + [AIMessage(content=submission.response)],
                "path_state": path_state,
            }

        if ctx.submitted_database:
            path_state["relevant_tables"] = tables_in_database(
                path_state["relevant_tables"], ctx.submitted_database
            )
            path_state["target_db"] = ctx.submitted_database
        path_state["sql_code"] = submission.sql
        analyses_used = custom_analyses_used(ctx, submission.sql, dialect)
        if ctx.accepted and ctx.accepted.rules:
            # The model drafts its response before execution. Show the real
            # result table and a deterministic explanation, never stale totals.
            if not ctx.accepted.current(ctx.user_id):
                path_state.pop("sql_code", None)
                path_state["unconstructable_explanation"] = enforcement.UNAVAILABLE
                return {"decision": "unconstructable", "path_state": path_state}
            prefix = (
                "I corrected the query before returning these results. "
                if ctx.rejected
                else "I verified the query. "
            )
            explanation = prefix + ctx.accepted.summary()
            answer = (
                enforcement.result_summary(submission.db_response.result) + explanation
            )
            record_thought(path_state, STEP_NAME, explanation)
        elif is_local():
            answer = local_result_answer(
                submission.db_response.result, sliced=submission.db_response.sliced
            )
        elif answer_synthesis_enabled():
            # ``state["llm"]`` is the non-reasoning client (``text_to_sql.main``
            # builds it with ``get_non_reasoning_llm_client``); the reasoning model
            # is ``state["reasoning_llm"]`` and stays on the loop. If the
            # non-reasoning call fails, ``invoke_with_structured_output`` retries
            # once on the reasoning model before synthesis gives up to the
            # rows-only answer.
            # A stub draft is no answer at all here either: synthesis can
            # keep the draft verbatim when the result exceeds its preview,
            # so normalise it to an empty draft before calling — its
            # empty-draft fallback then provides the result prose, as the
            # synthesis-off path already does below.
            draft = (
                submission.response
                if submission.response
                and not is_placeholder_string(submission.response)
                else ""
            )
            answer = synthesize_answer(
                state["llm"],
                question=get_standalone_question(state),
                sql=submission.sql,
                draft=draft,
                assumptions=submission.assumptions,
                result=submission.db_response.result,
                sliced=bool(getattr(submission.db_response, "sliced", False)),
                semantic_metadata={
                    "relevant_tables": path_state["relevant_tables"],
                    "custom_analyses_used": analyses_used,
                },
            )
        else:
            # Off by default: the answer is what the model wrote at ``submit``.
            # A stub draft is no answer at all: it falls back to the result
            # prose, as an empty one does, before any conflict note is
            # appended — otherwise the note alone would let the ellipsis
            # through as the answer.
            answer = (
                submission.response
                if submission.response
                and not is_placeholder_string(submission.response)
                else "Here is the result of the query."
            )
        assumptions = (
            "Reported from the query result." if is_local() else submission.assumptions
        )
        if submission.snapshot:
            # Added here rather than asked of synthesis, which can drop it.
            answer = f"{answer}\n\n{_SNAPSHOT}"
            assumptions = f"{assumptions}\n{_SNAPSHOT}".strip()
        if ctx.evidence_conflicts_applied:
            # Same reason: an answer that follows evidence the question
            # contradicts must say so, whoever wrote its words.
            note = evidence_conflict.answer_note(ctx.evidence_conflicts_applied)
            answer = f"{answer}\n\n{note}"
            assumptions = f"{assumptions}\n{note}".strip()
        if ctx.evidence_conflicts_mixed:
            # Same reason, neutrally: one ratio follows the evidence's
            # basis and another follows the question's, so the answer
            # must not claim it follows either side — but it must say
            # the two conflict, or the user gets the conflicting
            # number with no disclosure at all.
            note = evidence_conflict.mixed_basis_note(ctx.evidence_conflicts_mixed)
            answer = f"{answer}\n\n{note}"
            assumptions = f"{assumptions}\n{note}".strip()
        population_conflicts = evidence_conflict.episode_population_conflicts(ctx)
        if population_conflicts:
            # Same reason again, and the note is neutral — both phrases
            # are grounded in the two texts, so it is true whichever
            # population the query used and never claims a side was
            # followed. Without it, an answer under a population conflict
            # could present its number as if the two inputs agreed.
            note = evidence_conflict.population_note(population_conflicts)
            answer = f"{answer}\n\n{note}"
            assumptions = f"{assumptions}\n{note}".strip()
        path_state["sql_generation_result"] = SQLGenerationModel(
            thought=assumptions or _NO_ASSUMPTIONS,
            sql_code=submission.sql,
            response=answer,
        )
        path_state["sql_response_from_db"] = submission.db_response.result
        path_state["custom_analyses_used"] = analyses_used
        path_state.setdefault("candidates", [])
        if ctx.numeric_type_alignment:
            path_state["result_numeric_kinds"] = submission.db_response.numeric_kinds
            path_state["result_numeric_kinds_sql"] = submission.sql
            path_state["result_values_digest"] = submission.db_response.values_digest
        return {"decision": "valid_sql", "path_state": path_state}
