# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Version-specific publication. No writes to the source, glossary or search index."""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from auto_ontology.connectors.postgres import PostgresDatabase
from auto_ontology.dal import schema as s
from auto_ontology.dal.session import store, write_transaction
from auto_ontology.retrieval.text_to_sql.governed import (
    enabled,
    render_answer,
    resolve_question,
)
from auto_ontology.utils.discovery_intents import intent_hash, prefixes
from .definitions import read_definition
from .governed_sql import calculate, digest, reviewed_sql, source_query

Row = dict[str, Any]
pub = s.discovery_publication


def _identity(actor: str) -> None:
    if not actor.strip():
        raise ValueError("Publication requires a user")


def _get(publication_id: str, *, lock: bool = False) -> Row:
    query = select(pub).where(pub.c.id == publication_id)
    rows = (
        store().query_write(query.with_for_update())
        if lock
        else store().query_read(query)
    )
    if not rows:
        raise LookupError("Publication unavailable")
    return rows[0]


def _receipt(row: Row) -> Row:
    return {
        key: row[key]
        for key in (
            "id",
            "definition_id",
            "review_id",
            "definition_hash",
            "sql_hash",
            "status",
            "receipt",
            "failure_category",
            "created_at",
            "verified_at",
        )
    }


def _readback(row: Row, *, lock: bool = False) -> Row:
    definition = read_definition(row["definition_id"], approved=True, lock=lock)
    contract = definition["contract"]
    expected = reviewed_sql(source_query(contract), contract)
    intent = s.discovery_intent
    indexed = store().query_read(
        select(intent.c.intent_hash).where(
            intent.c.definition_id == definition["id"],
            intent.c.database_id == contract["database_id"],
        )
    )
    if (
        row["review_id"] != definition["review_id"]
        or row["definition_hash"] != definition["definition_hash"]
        or row["sql"] != expected
        or row["sql_hash"] != digest(expected)
        or {i["intent_hash"] for i in indexed}
        != {intent_hash(q) for q in [definition["question"], *contract["aliases"]]}
    ):
        raise ValueError("Publication readback failed")
    return definition


def _candidate(definition: Row, status: str, publication_id: str | None = None) -> Row:
    contract = definition["contract"]
    return dict(
        publication_id=publication_id,
        status=status,
        question=definition["question"],
        **{
            key: contract.get(key)
            for key in (
                "aliases",
                "database_name",
                "issuer_hash",
                "period_start",
                "valid_from",
                "valid_until",
                "unit",
            )
        },
    )


def stage_definition(definition_id: str, *, definition_hash: str, actor: str) -> Row:
    """Stage only the exact definition seen by the publisher and the reviewer."""
    _identity(actor)
    with write_transaction():
        definition = read_definition(definition_id, approved=True, lock=True)
        if definition_hash != definition["definition_hash"]:
            raise ValueError("Definition changed")
        contract = definition["contract"]
        statement = reviewed_sql(source_query(contract), contract)
        row = store().query_write(
            pub.insert()
            .values(
                definition_id=definition_id,
                review_id=definition["review_id"],
                publisher=actor,
                definition_hash=definition_hash,
                sql=statement,
                sql_hash=digest(statement),
            )
            .returning(pub)
        )[0]
        return _receipt(row)


def _probe(row: Row, definition: Row, actor: str, month: date | None) -> Row:
    """Exercise the chat resolver privately without exposing a staged rule."""
    candidate = _candidate(definition, "verified", row["id"])
    db = candidate["database_name"]
    question = candidate["question"]
    outside = "unreviewed"
    if digest(outside) == candidate["issuer_hash"]:
        outside = "other"
    negative = f"{question} for issuer {outside}"
    if month:
        if month.day != 1:
            raise ValueError("Expected the start of a UTC month")
        question = f"{question} in {month:%Y-%m} UTC"
        negative = f"{negative} in {month:%Y-%m} UTC"
    match = resolve_question(question, database_name=db, candidates=[candidate])
    miss = resolve_question(negative, database_name=db, candidates=[candidate])
    if (
        not match
        or match.publication_id != row["id"]
        or not miss
        or not miss.clarification
        or miss.publication_id
    ):
        raise ValueError("Unverified scope")
    scope = source_query(definition["contract"])
    with closing(PostgresDatabase(next(iter(scope.scopes.values())).dsn)) as connector:
        result = calculate(
            definition, connector, issuer=match.issuer, month=match.month
        )
    answer = render_answer(
        result, database_name=db, issuer=match.issuer, month=match.month
    )
    return dict(
        verified_by=actor,
        definition_hash=row["definition_hash"],
        sql_hash=row["sql_hash"],
        probe_sql_hash=digest(result["sql"]),
        question_hash=digest(question),
        negative_question_hash=digest(negative),
        negative_refused=True,
        row_count=len(result["rows"]),
        rows_hash=digest(json.dumps(result["rows"], default=str, sort_keys=True)),
        answer_hash=digest(answer),
        probe_month=str(match.month) if match.month else None,
    )


def _quarantine(publication_id: str, reason: str) -> None:
    store().query_write(
        pub.update()
        .where(pub.c.id == publication_id, pub.c.status.in_(("staged", "verified")))
        .values(status="failed", failure_category=reason)
    )


def verify_publication(
    publication_id: str, *, actor: str, month: date | None = None
) -> Row:
    """Commit a fresh proof. The definition stays private until activation."""
    _identity(actor)
    row = _get(publication_id)
    if row["status"] != "staged":
        raise ValueError("Only staged definitions can be verified")
    try:
        definition = _readback(row)
        proof = _probe(row, definition, actor, month)
        with write_transaction():
            current = _get(publication_id, lock=True)
            if current["status"] != "staged":
                raise ValueError("Publication changed")
            _readback(current, lock=True)
            if any(
                current[k] != row[k]
                for k in ("definition_id", "review_id", "definition_hash", "sql_hash")
            ):
                raise ValueError("Publication changed")
            return _receipt(
                store().query_write(
                    pub.update()
                    .where(pub.c.id == publication_id)
                    .values(receipt=proof, verified_at=func.now())
                    .returning(pub)
                )[0]
            )
    except Exception:
        # No raw parser, connection or source values in receipts or API errors.
        store().query_write(
            pub.update()
            .where(pub.c.id == publication_id, pub.c.status == "staged")
            .values(status="failed", failure_category="verification_failed")
        )
        raise ValueError("Verification failed") from None


def _verified(row: Row) -> bool:
    proof = row["receipt"] or {}
    return bool(
        row["verified_at"]
        and proof.get("negative_refused") is True
        and proof.get("negative_question_hash")
        and proof.get("definition_hash") == row["definition_hash"]
        and proof.get("sql_hash") == row["sql_hash"]
        and proof.get("verified_by")
        and proof.get("question_hash")
        and proof.get("probe_sql_hash")
        and (
            row["status"] != "verified"
            or (proof.get("activated_at") and proof.get("activated_by"))
        )
        and proof.get("rows_hash")
        and proof.get("answer_hash")
        and proof.get("row_count", 0) > 0
    )


def _check_conflicts(definition: Row) -> None:
    """Serialize activations per source and reject indistinguishable rules."""
    contract = definition["contract"]
    db, intent = s.catalog_database, s.discovery_intent
    store().query_write(
        select(db.c.id).where(db.c.id == contract["database_id"]).with_for_update()
    )
    keys = [intent_hash(q) for q in [definition["question"], *contract["aliases"]]]
    active = store().query_read(
        select(intent.c.definition_id)
        .distinct()
        .join(pub, pub.c.definition_id == intent.c.definition_id)
        .where(
            intent.c.database_id == contract["database_id"],
            intent.c.intent_hash.in_(keys),
            pub.c.status == "verified",
        )
    )
    for row in active:
        try:
            other = read_definition(row["definition_id"], approved=True)["contract"]
        except (LookupError, ValueError):
            continue  # An obsolete version cannot answer a new question.
        if other["issuer_hash"] != contract["issuer_hash"]:
            continue
        if any(
            a["valid_until"] and b["valid_from"] and a["valid_until"] <= b["valid_from"]
            for a, b in ((contract, other), (other, contract))
        ):
            continue
        raise ValueError("Conflicting active question")


def activate_publication(publication_id: str, *, actor: str) -> Row:
    _identity(actor)
    try:
        with write_transaction():
            row = _get(publication_id, lock=True)
            if row["status"] != "staged" or not _verified(row):
                raise ValueError("Verification required")
            try:
                definition = _readback(row, lock=True)
            except Exception:
                _quarantine(publication_id, "readback_failed")
            else:
                _check_conflicts(definition)
                receipt = dict(
                    row["receipt"],
                    activated_by=actor,
                    activated_at=datetime.now(timezone.utc).isoformat(),
                )
                return _receipt(
                    store().query_write(
                        pub.update()
                        .where(pub.c.id == publication_id)
                        .values(status="verified", receipt=receipt)
                        .returning(pub)
                    )[0]
                )
    except IntegrityError:
        raise ValueError("Already active") from None
    raise ValueError("Readback failed")


def withdraw_publication(publication_id: str, *, actor: str) -> Row:
    """An explicit new staging and verification is required for restoration."""
    _identity(actor)
    with write_transaction():
        row = _get(publication_id, lock=True)
        receipt = dict(
            row["receipt"] or {},
            withdrawn_by=actor,
            withdrawn_at=datetime.now(timezone.utc).isoformat(),
        )
        if row["status"] == "revoked":
            return _receipt(row)
        return _receipt(
            store().query_write(
                pub.update()
                .where(pub.c.id == publication_id)
                .values(status="revoked", receipt=receipt)
                .returning(pub)
            )[0]
        )


def read_publication(publication_id: str) -> Row:
    row = _get(publication_id)
    if row["status"] in {"staged", "verified"}:
        _readback(row)
    return _receipt(row)


def read_rule_candidates(
    database_name: str | None, *, questions: tuple[str, ...]
) -> list[Row]:
    """Retrieve only matching intents. No evidence, SQL or rows go to a model."""
    if not enabled():
        return []
    lookup = prefixes(questions)
    intent, db = s.discovery_intent, s.catalog_database
    query = (
        select(
            intent.c.intent_hash,
            intent.c.definition_id,
            db.c.name.label("database_name"),
            pub.c.id.label("publication_id"),
        )
        .select_from(
            intent.join(db).outerjoin(
                pub,
                (pub.c.definition_id == intent.c.definition_id)
                & (pub.c.status == "verified"),
            )
        )
        .where(intent.c.intent_hash.in_(list(lookup)))
    )
    result = []
    loaded = set()
    for row in store().query_read(query):
        ident = row["publication_id"]
        key = row["definition_id"]
        if key in loaded:
            continue
        try:
            if not key or row["database_name"] != database_name:
                raise LookupError("Inactive or out of scope")
            definition = read_definition(key, approved=bool(ident))
        except (LookupError, ValueError):
            # After a privacy purge the index retains only the digest. Use
            # the request's own prefix to stop fallback to unconstrained SQL.
            result.append(
                dict(
                    question=lookup[row["intent_hash"]],
                    aliases=[],
                    database_name=None,
                    status="unavailable",
                    publication_id=None,
                )
            )
            continue
        loaded.add(key)
        status = "verified" if ident else "unavailable"
        limitation = definition["contract"].get("limitation")
        if (
            not ident
            and definition["current_evidence"]
            and limitation
            in {
                "reporting_basis_required",
                "line_allocation_not_identifiable",
            }
        ):
            status = limitation
        result.append(_candidate(definition, status, ident))
    return result


def execute_rule(
    publication_id: str,
    *,
    connector: PostgresDatabase,
    issuer: str | None,
    month: date | None,
) -> Row:
    if not enabled():
        raise ValueError("Governed rules disabled")
    row = _get(publication_id)
    if row["status"] != "verified" or not _verified(row):
        raise ValueError("Inactive definition")
    try:
        definition = _readback(row)
    except (ValueError, LookupError):
        _quarantine(publication_id, "readback_failed")
        raise
    result = calculate(definition, connector, issuer=issuer, month=month)
    # Do not return observations after concurrent withdrawal or a scope change.
    current = _get(publication_id)
    if (
        current["status"] != "verified"
        or not _verified(current)
        or current["definition_hash"] != result["version"]
    ):
        raise ValueError("Publication changed")
    _readback(current)
    return result
