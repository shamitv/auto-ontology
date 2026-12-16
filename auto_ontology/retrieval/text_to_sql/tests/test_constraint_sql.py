# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Published measure rules apply to executable SQL, regardless of retrieval."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
import sqlglot

from auto_ontology.retrieval.text_to_sql.react.constraint_sql import (
    applicable_constraints,
    validate_constraints,
)
from auto_ontology.semantic.constraints.models import SqlConstraint

RULE = SqlConstraint(
    id="order-measure",
    version="v1",
    parent_schema="warehouse",
    parent_table="web_order_line",
    parent_keys=["web_order_id", "line_no"],
    child_schema="warehouse",
    child_table="outbound_shipment_line",
    child_keys=["web_order_id", "order_line_no"],
    measure="amount",
    unit="USD",
    aggregations=["sum"],
    cardinality="one_to_many",
    join_policy="preaggregate",
    population="all_parents",
)
HEAD = "SELECT SUM(p.amount), SUM(s.qty) FROM web_order_line p "
ON = " ON p.web_order_id = s.web_order_id AND p.line_no = s.order_line_no"
DETAIL = """(
    SELECT web_order_id, order_line_no, SUM(qty) qty
    FROM outbound_shipment_line GROUP BY web_order_id, order_line_no
) s"""
RAW = HEAD + "LEFT JOIN outbound_shipment_line s" + ON
SAFE = HEAD + "LEFT JOIN " + DETAIL + ON


def _check(sql: str, *rules: SqlConstraint) -> list[str]:
    statement = sqlglot.parse_one(sql, read="postgres")
    return validate_constraints(statement, list(rules) or [RULE])


def test_shipment_splits_equal_prices_and_unmatched_lines() -> None:
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE web_order_line (web_order_id int, line_no int, amount int);
        INSERT INTO web_order_line VALUES (1,1,15), (1,2,15), (2,1,7);
        CREATE TABLE outbound_shipment_line (web_order_id int, order_line_no int, qty int);
        INSERT INTO outbound_shipment_line VALUES (1,1,2), (1,1,1), (1,2,2);
    """)
    assert db.execute(SAFE).fetchone() == (37, 5)
    assert _check(SAFE) == []
    for sql, wrong in [
        (RAW, 52),
        (RAW.replace("SUM(p.amount)", "SUM(DISTINCT p.amount)"), 22),
        (SAFE.replace("LEFT JOIN", "JOIN"), 30),
        (SAFE + " WHERE s.qty > 0", 30),
        (SAFE.replace(" AND p.line_no = s.order_line_no", ""), 67),
    ]:
        assert db.execute(sql).fetchone()[0] == wrong
        assert _check(sql)
    db.close()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) FROM web_order_line",
        'SELECT SUM("amount") FROM "warehouse"."web_order_line"',
        "SELECT web_order_id, SUM(amount) FROM web_order_line GROUP BY web_order_id",
        SAFE.replace("GROUP BY web_order_id, order_line_no", "GROUP BY 1, 2"),
        SAFE.replace("p.line_no = s.order_line_no", "(s.order_line_no = p.line_no)"),
        SAFE.replace("web_order_line p", "(SELECT * FROM warehouse.web_order_line) p"),
        """WITH orders AS (SELECT web_order_id oid, line_no ln, amount val
                           FROM warehouse.web_order_line),
                shipments AS (SELECT web_order_id k, order_line_no l, SUM(qty) n
                              FROM warehouse.outbound_shipment_line GROUP BY 1, 2)
           SELECT SUM(o.val), SUM(q.n)
           FROM orders o LEFT JOIN (SELECT k AS k2, l, n FROM shipments) q
             ON q.l = o.ln AND q.k2 = o.oid""",
        """WITH shipments (web_order_id, line_no, qty) AS (
               SELECT web_order_id, order_line_no, SUM(qty)
               FROM outbound_shipment_line GROUP BY 1, 2)
           SELECT SUM(p.amount), SUM(s.qty) FROM web_order_line p
           LEFT JOIN shipments s USING (web_order_id,line_no)""",
    ],
)
def test_safe_projections_and_grouping(sql: str) -> None:
    assert _check(sql) == []
    assert applicable_constraints(sqlglot.parse_one(sql, read="postgres"), [RULE]) == [
        RULE
    ]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) FROM another_schema.web_order_line",
        "SELECT SUM(amount) FROM outbound_shipment_line",
        "SELECT SUM(s.amount) FROM web_order_line p JOIN outbound_shipment_line s ON TRUE",
        "SELECT COUNT(*) FROM web_order_line p JOIN outbound_shipment_line s" + ON,
        "SELECT COUNT(s.qty) FROM web_order_line p JOIN outbound_shipment_line s" + ON,
        "WITH a AS (SELECT * FROM web_order_line) SELECT COUNT(*) FROM a",
        "WITH web_order_line AS (SELECT amount FROM another_table) SELECT SUM(amount) FROM web_order_line",
        "SELECT amount FROM another_table WHERE id IN (SELECT web_order_id FROM web_order_line)",
    ],
)
def test_unrelated_queries_and_shipment_counts_remain_unaffected(sql: str) -> None:
    blocked = RULE.model_copy(update={"blocked": True})
    assert _check(sql, blocked) == []
    assert applicable_constraints(sqlglot.parse_one(sql), [blocked]) == []


def test_schema_resolution_uses_connector_default_for_unqualified_table() -> None:
    statement = sqlglot.parse_one(RAW)
    assert validate_constraints(statement, [RULE], default_schema="warehouse")
    assert validate_constraints(statement, [RULE], default_schema="other") == []
    assert validate_constraints(statement, []) == []


@pytest.mark.parametrize(
    "sql",
    [
        RAW,
        RAW.replace("SUM(p.amount)", "p.amount"),
        RAW.replace("SUM(p.amount)", "SUM(DISTINCT p.amount)"),
        RAW.replace("SUM(p.amount)", "SUM(COALESCE(p.amount, 0))"),
        RAW.replace("SUM(p.amount)", "SUM((SELECT p.amount))"),
        RAW.replace("SUM(p.amount)", "row_to_json(p)"),
        RAW.replace("SUM(p.amount)", "p.*"),
        RAW.replace("web_order_line p", "(SELECT * FROM web_order_line) p"),
        RAW.replace(
            "web_order_line p",
            "(SELECT amount AS price, web_order_id, line_no FROM web_order_line) p",
        ).replace("p.amount", "p.price"),
        RAW.replace(
            "outbound_shipment_line s", "(SELECT * FROM outbound_shipment_line) s"
        ),
        "SELECT SUM(x.val) FROM (SELECT p.amount AS val FROM web_order_line p LEFT JOIN outbound_shipment_line s"
        + ON
        + ") x",
        "WITH x AS (SELECT p.* FROM web_order_line p LEFT JOIN outbound_shipment_line s"
        + ON
        + ") SELECT SUM(amount) FROM x",
        "WITH x AS (SELECT p.amount * 1 AS val FROM web_order_line p LEFT JOIN outbound_shipment_line s"
        + ON
        + ") SELECT SUM(val) FROM x",
        "SELECT SUM(q.v) FROM (SELECT amount FROM web_order_line UNION ALL SELECT 1) q(v)",
        "SELECT SUM(p.v) FROM web_order_line AS p(v, a, b)",
        "SELECT SUM(p.v) FROM (SELECT * FROM web_order_line) AS p(v, a, b)",
        "SELECT SUM((SELECT p.amount FROM web_order_line p WHERE p.web_order_id=s.web_order_id)) FROM outbound_shipment_line s",
        "SELECT SUM(amount) FROM web_order_line p WHERE EXISTS (SELECT 1 FROM outbound_shipment_line s WHERE p.web_order_id=s.web_order_id)",
    ],
)
def test_disguised_or_unresolved_measure_never_bypasses_policy(sql: str) -> None:
    statement = sqlglot.parse_one(sql, read="postgres")
    assert validate_constraints(statement, [RULE])
    assert applicable_constraints(statement, [RULE]) == [RULE]


@pytest.mark.parametrize(
    "sql",
    [
        SAFE.replace("LEFT JOIN", "FULL JOIN"),
        SAFE.replace("LEFT JOIN", "RIGHT JOIN"),
        SAFE.replace("AND", "OR"),
        SAFE.replace("s.order_line_no", "s.web_order_id"),
        SAFE.replace("p.line_no = s.order_line_no", "p.line_no + 1 = s.order_line_no"),
        SAFE.replace("p.line_no = s.order_line_no", "1=1"),
        SAFE.replace(
            "AND p.line_no = s.order_line_no",
            "AND (p.line_no = s.order_line_no OR s.qty > 0)",
        ),
        SAFE.replace(
            "SELECT web_order_id, order_line_no",
            "SELECT web_order_id, order_line_no + 1 AS order_line_no",
        ),
        SAFE.replace(
            "GROUP BY web_order_id, order_line_no",
            "GROUP BY web_order_id, order_line_no, shipment_id",
        ),
        SAFE.replace(
            "GROUP BY web_order_id, order_line_no",
            "GROUP BY ROLLUP(web_order_id, order_line_no)",
        ),
        SAFE.replace(
            "GROUP BY web_order_id, order_line_no",
            "GROUP BY GROUPING SETS ((web_order_id,order_line_no), ())",
        ),
        SAFE.replace("GROUP BY web_order_id, order_line_no", "GROUP BY web_order_id"),
        SAFE.replace("outbound_shipment_line", "other_table"),
        SAFE.replace(
            "SUM(p.amount)", "SUM(CASE WHEN s.qty > 0 THEN p.amount ELSE 0 END)"
        ),
        SAFE + " WHERE s.qty IS NOT NULL",
        SAFE.replace("SUM(p.amount)", "SUM(p.amount) FILTER(WHERE s.qty > 0)"),
        "SELECT SUM(z.v) FROM ("
        + SAFE.replace("SUM(p.amount), SUM(s.qty)", "p.amount v, s.qty")
        + ") z WHERE z.qty > 0",
    ],
)
def test_complete_unmodified_pairs_exact_grouping_and_all_parents(sql: str) -> None:
    assert _check(sql)


def test_correction_is_actionable_and_resubmission_never_waives() -> None:
    feedback = _check(RAW)
    assert "GROUP BY web_order_id, order_line_no" in feedback[0]
    assert _check(RAW) == feedback
    message = _check(SAFE.replace(" AND p.line_no = s.order_line_no", ""))[0]
    assert "web_order_line.line_no = outbound_shipment_line.order_line_no" in message
    assert _check(SAFE) == []


def test_aggregate_permissions_follow_renamed_expressions() -> None:
    assert _check("SELECT SUM(DISTINCT amount) FROM web_order_line")
    assert _check("SELECT SUM(v) FROM (SELECT DISTINCT amount v FROM web_order_line) q")
    sql = "WITH q AS (SELECT amount AS v FROM web_order_line) SELECT AVG(v) FROM q"
    assert _check(sql)
    assert _check(sql, RULE.model_copy(update={"aggregations": ["avg"]})) == []


def test_each_detail_needs_an_independent_group_and_key() -> None:
    returns = RULE.model_copy(update={"id": "r2", "child_table": "returns"})
    extra = DETAIL.replace("outbound_shipment_line", "returns").replace(") s", ") r")
    on = ON.replace("s.", "r.")
    sql = SAFE + " LEFT JOIN " + extra + on
    assert _check(sql, RULE, returns) == []
    assert _check(sql, RULE)
    assert _check(sql.replace(extra, "returns r"), RULE, returns)
    assert _check(sql.replace("p.line_no = r.", "s.order_line_no = r."), RULE, returns)
    assert _check(
        SAFE.replace(
            "FROM outbound_shipment_line",
            "FROM outbound_shipment_line JOIN returns ON TRUE",
        ),
        RULE,
        returns,
    )


def test_join_direction_cardinality_and_prohibition() -> None:
    allow = RULE.model_copy(
        update={"join_policy": "allow", "cardinality": "one_to_one"}
    )
    assert _check(RAW, allow) == []
    assert _check(RAW, allow.model_copy(update={"cardinality": "one_to_many"}))
    assert _check(SAFE, RULE.model_copy(update={"join_policy": "prohibit"}))
    matched = RULE.model_copy(update={"population": "matched"})
    assert _check("SELECT SUM(amount) FROM web_order_line", matched)
    assert _check(SAFE, matched)
    assert _check(SAFE.replace("LEFT JOIN", "INNER JOIN"), matched) == []


def test_event_in_half_open_parent_interval() -> None:
    rule = RULE.model_copy(
        update={
            "join_policy": "allow",
            "cardinality": "one_to_one",
            "event_column": "event_at",
            "start_column": "effective_at",
            "end_column": "expires_at",
        }
    )
    after = " AND s.event_at >= p.effective_at"
    before = " AND (p.expires_at > s.event_at OR p.expires_at IS NULL)"
    assert _check(RAW + after + before, rule) == []
    assert _check(RAW + after, rule)
    assert _check(RAW + after + before.replace(">", ">="), rule)
    assert _check(RAW + after.replace(">=", ">") + before, rule)
    assert _check(
        RAW + after + " AND (p.expires_at > s.event_at OR s.event_at IS NULL)", rule
    )


SCOPED = RULE.model_copy(
    update={
        "issuer_column": "issuer",
        "issuer_value": "issuer-a",
        "unit_column": "currency",
        "date_column": "booked",
        "valid_from": date(2026, 1, 1),
        "valid_until": date(2027, 1, 1),
    }
)
PREDICATE = "issuer='issuer-a' AND currency='USD' AND booked >= DATE '2026-01-01' AND booked < DATE '2027-01-01'"
BASE = "SELECT SUM(amount) FROM web_order_line WHERE "


@pytest.mark.parametrize(
    "change",
    [
        ("issuer-a", "issuer-b"),
        ("USD", "EUR"),
        ("2026-01-01", "2025-12-31"),
        ("< DATE", "<= DATE"),
        ("2027-01-01", "2027-01-02"),
        (" AND ", " OR "),
        ("currency='USD'", "currency IN ('USD','EUR')"),
        ("issuer='issuer-a'", "UPPER(issuer)='issuer-a'"),
    ],
)
def test_missing_or_mismatched_scope_needs_clarification(
    change: tuple[str, str],
) -> None:
    errors = _check(BASE + PREDICATE.replace(*change), SCOPED)
    assert errors
    assert all(
        v not in errors[0] for v in ("issuer-a", "issuer-b", "USD", "EUR", "2026")
    )


def test_predicates_must_precede_aggregation() -> None:
    assert _check(BASE + PREDICATE, SCOPED) == []
    assert (
        _check(
            BASE
            + "issuer='issuer-a' AND 'USD'=currency AND booked BETWEEN '2026-01-01' AND '2026-12-31'",
            SCOPED,
        )
        == []
    )
    assert (
        _check(
            "WITH x AS (SELECT * FROM web_order_line WHERE "
            + PREDICATE
            + ") SELECT SUM(amount) FROM x",
            SCOPED,
        )
        == []
    )
    assert _check(
        "WITH x AS (SELECT SUM(amount) v, issuer, currency, booked FROM web_order_line GROUP BY issuer, currency, booked) SELECT SUM(v) FROM x WHERE "
        + PREDICATE,
        SCOPED,
    )


def test_currency_can_be_preserved_without_conversion() -> None:
    rule = RULE.model_copy(update={"unit_column": "currency"})
    assert (
        _check(
            "SELECT currency, SUM(amount) FROM web_order_line GROUP BY currency", rule
        )
        == []
    )
    assert _check("SELECT SUM(amount) FROM web_order_line", rule)
    assert _check("SELECT SUM(amount) FROM web_order_line GROUP BY currency", rule)
    assert _check(
        "SELECT SUM(v) FROM (SELECT currency, SUM(amount) v FROM web_order_line GROUP BY currency) t",
        rule,
    )
    assert _check(
        "SELECT currency, SUM(amount) FROM web_order_line WHERE currency='EUR' GROUP BY currency",
        rule,
    )


def test_non_overlapping_versions_and_no_disclosure() -> None:
    prior = SCOPED.model_copy(
        update={
            "version": "prior",
            "valid_from": date(2025, 1, 1),
            "valid_until": date(2026, 1, 1),
            "blocked": True,
        }
    )
    other = SCOPED.model_copy(
        update={"version": "other", "issuer_value": "issuer-b", "blocked": True}
    )
    rules = [SCOPED, prior, other]
    assert _check(BASE + PREDICATE, *rules) == []
    assert applicable_constraints(sqlglot.parse_one(BASE + PREDICATE), rules) == [
        SCOPED
    ]
    for query in [
        BASE + PREDICATE.replace("issuer-a", "issuer-b"),
        BASE + PREDICATE.replace("2026-01-01", "2025-12-31"),
        RAW,
        "SELECT * FROM web_order_line",
    ]:
        errors = _check(query, *rules)
        assert errors
        assert all(
            secret not in str(errors)
            for secret in ("amount", "issuer", "USD", "warehouse", "order", "prior")
        )
        assert any(
            r.blocked for r in applicable_constraints(sqlglot.parse_one(query), rules)
        )


def test_purged_scope_blocks_even_without_child_metadata() -> None:
    blocked = RULE.model_copy(
        update={
            "blocked": True,
            "child_table": "",
            "child_schema": "",
            "child_keys": [],
            "parent_keys": [],
            "aggregations": [],
        }
    )
    assert _check(SAFE, blocked) == _check(
        "SELECT SUM(amount) FROM web_order_line", blocked
    )
    assert _check(RAW, blocked)
    assert _check("SELECT COUNT(*) FROM web_order_line", blocked) == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount * 1.1) FROM web_order_line",
        "SELECT SUM(amount * exchange_rate) FROM web_order_line",
        "SELECT SUM(amount) * 100 FROM web_order_line",
        "SELECT SUM(amount) / NULLIF(COUNT(*), 0) FROM web_order_line",
        "SELECT SUM(amount) + SUM(tax) FROM web_order_line",
        "SELECT SUM(amount + tax) FROM web_order_line",
        "SELECT SUM(ABS(amount)) FROM web_order_line",
        "SELECT SUM(COALESCE(amount, other_price)) FROM web_order_line",
        "SELECT SUM(amount) OVER () FROM web_order_line",
        "SELECT SUM(v) FROM (SELECT amount/2 AS v FROM web_order_line) q",
        "SELECT v * 2 FROM (SELECT SUM(amount) AS v FROM web_order_line) q",
        "SELECT q.sum * 2 FROM (SELECT SUM(amount) FROM web_order_line) q",
        "SELECT SUM(v) FROM (SELECT SUM(amount) AS v FROM web_order_line) q",
        "SELECT SUM(v) FROM (SELECT amount AS v FROM web_order_line GROUP BY amount) q",
        "SELECT SUM(v) FROM (SELECT amount AS v, generate_series(1,2) FROM web_order_line) q",
        SAFE.replace("SUM(qty) qty", "SUM(qty) qty, generate_series(1,3)"),
    ],
)
def test_unsupported_measure_transforms_or_chained_aggregates(sql: str) -> None:
    assert _check(sql)


@pytest.mark.parametrize(
    "expr",
    [
        "ROUND(SUM(amount)::numeric,2)",
        "COALESCE(SUM(amount),0)",
        "SUM(COALESCE(amount,0))",
        "SUM((amount))",
    ],
)
def test_zero_fallback_and_numeric_formatting(expr: str) -> None:
    assert _check(f"SELECT {expr} FROM web_order_line") == []


TEMPORAL = RULE.model_copy(
    update={
        "event_column": "event_at",
        "start_column": "start_at",
        "end_column": "end_at",
    }
)
LATERAL = (
    HEAD
    + """LEFT JOIN LATERAL (
    SELECT c.web_order_id, c.order_line_no, SUM(c.qty) AS qty
    FROM outbound_shipment_line c
    WHERE c.event_at >= p.start_at AND (c.event_at < p.end_at OR p.end_at IS NULL)
    GROUP BY c.web_order_id, c.order_line_no
) s"""
    + ON
)


def test_event_filter_runs_before_preaggregation_in_bounded_lateral() -> None:
    assert _check(LATERAL, TEMPORAL) == []
    assert (
        _check(
            LATERAL.replace(
                "c.event_at < p.end_at OR p.end_at IS NULL",
                "p.end_at IS NULL OR c.event_at < p.end_at",
            ),
            TEMPORAL,
        )
        == []
    )
    assert _check(LATERAL.replace(" OR p.end_at IS NULL", ""), TEMPORAL)
    assert _check(
        LATERAL.replace(" OR p.end_at IS NULL", " OR p.start_at IS NULL"), TEMPORAL
    )
    assert _check(
        LATERAL.replace(" OR p.end_at IS NULL", " OR p.end_at IS NOT NULL"), TEMPORAL
    )
    assert (
        _check(
            LATERAL.replace("c.event_at >= p.start_at", "p.start_at <= c.event_at"),
            TEMPORAL,
        )
        == []
    )
    assert (
        _check(
            LATERAL.replace("LEFT JOIN", "INNER JOIN"),
            TEMPORAL.model_copy(update={"population": "matched"}),
        )
        == []
    )
    assert _check(LATERAL, RULE)
    assert _check(SAFE, TEMPORAL)
    assert _check(
        RAW + " AND s.event_at >= p.start_at AND s.event_at < p.end_at", TEMPORAL
    )


@pytest.mark.parametrize(
    "sql",
    [
        LATERAL.replace("c.event_at < p.end_at", "c.event_at <= p.end_at"),
        LATERAL.replace("c.event_at >= p.start_at", "c.event_at > p.start_at"),
        LATERAL.replace("c.event_at < p.end_at", "c.event_at < c.end_at"),
        LATERAL.replace("c.event_at >= p.start_at", "p.start_at <= p.end_at"),
        LATERAL.replace("c.event_at < p.end_at", "TRUE"),
        LATERAL.replace("c.event_at < p.end_at", "c.event_at < p.end_at OR TRUE"),
        LATERAL.replace("c.event_at < p.end_at", "c.event_at < p.end_at AND c.qty > 0"),
        LATERAL.replace("c.order_line_no\n)", "c.order_line_no, c.event_at\n)"),
        LATERAL.replace("SUM(c.qty)", "SUM(p.amount)").replace("SUM(p.amount), ", ""),
        LATERAL.replace("SUM(c.qty)", "SUM(p.other_price)"),
        LATERAL.replace("SUM(c.qty)", "SUM(qty)"),
        LATERAL.replace("p.web_order_id = s.web_order_id", "TRUE"),
        LATERAL.replace("GROUP BY", "AND p.amount IS NOT NULL GROUP BY"),
    ],
)
def test_arbitrary_lateral_correlations_are_not_a_proof(sql: str) -> None:
    assert _check(sql, TEMPORAL)


@pytest.mark.parametrize(
    "sql",
    [
        SAFE + " AND FALSE",
        SAFE + " AND p.amount > 0",
        SAFE + " AND s.qty = p.ordered",
        SAFE + " WHERE s IS NOT NULL",
        SAFE.replace("SUM(qty) qty", "COUNT(*) qty") + " WHERE s.qty > 0",
        SAFE.replace("SUM(qty) qty", "1 qty") + " WHERE s.qty > 0",
        SAFE.replace("p.line_no", 'p."Line_No"'),
        'SELECT SUM(p.amount) FROM web_order_line p JOIN outbound_shipment_line "P" ON TRUE',
        'SELECT SUM("P".amount) FROM web_order_line "P" JOIN outbound_shipment_line p ON TRUE',
        "SELECT SUM(p.amount) FROM web_order_line p, LATERAL (SELECT p.amount AS val) s",
        "SELECT (SELECT SUM(amount) FROM web_order_line) / 2",
        "SELECT SUM(amount) FROM web_order_line GROUP BY GROUPING SETS ((web_order_id), ())",
    ],
)
def test_implicit_references_and_additional_join_conditions(sql: str) -> None:
    assert _check(sql)


def test_check_does_not_rewrite_original_sql() -> None:
    statement = sqlglot.parse_one(SAFE.upper(), read="postgres")
    original = statement.sql()
    assert validate_constraints(statement, [RULE]) == []
    assert statement.sql() == original


@pytest.mark.parametrize(
    "query",
    [
        "SELECT SUM((p).amount * 2) FROM web_order_line p",
        "SELECT SUM((q.rec).amount) FROM (SELECT p rec FROM web_order_line p) q",
        "SELECT SUM(amount::numeric(8,0)) FROM web_order_line",
        "SELECT SUM(ROUND(amount::numeric,0)) FROM web_order_line",
        "SELECT SUM(amount) FROM (SELECT * FROM web_order_line LIMIT 10) q",
        "SELECT DISTINCT SUM(amount) FROM web_order_line GROUP BY web_order_id",
    ],
)
def test_lossy_rewrites_and_whole_row_projections(query: str) -> None:
    assert _check(query)


@pytest.mark.parametrize(
    "query",
    [
        "WITH unused AS (SELECT amount FROM web_order_line) SELECT 1",
        "SELECT COUNT(*) FROM web_order_line UNION ALL SELECT COUNT(*) FROM outbound_shipment_line",
        "SELECT line_no FROM web_order_line UNION ALL SELECT order_line_no FROM outbound_shipment_line",
    ],
)
def test_unused_or_unread_measure_is_not_a_calculation(query: str) -> None:
    assert applicable_constraints(sqlglot.parse_one(query), [RULE]) == []
    assert _check(query, RULE.model_copy(update={"blocked": True})) == []


def test_cte_reuse_cannot_substitute_an_earlier_alias_in_second_join() -> None:
    sql = "WITH totals AS " + DETAIL.removesuffix(" s") + " " + HEAD
    sql += "LEFT JOIN totals s" + ON + " LEFT JOIN totals t" + ON
    assert _check(sql)


def test_symmetric_date_range_cannot_prove_effective_window() -> None:
    sql = (
        BASE
        + "issuer='issuer-a' AND currency='USD' AND booked BETWEEN SYMMETRIC '2028-01-01' AND '2025-01-01'"
    )
    assert _check(sql, SCOPED)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM((SELECT (row_to_json(p.*)->>'amount')::numeric)) FROM web_order_line p LEFT JOIN outbound_shipment_line d ON TRUE",
        "SELECT SUM(t.val) FROM web_order_line p, LATERAL (SELECT (row_to_json(p.*)->>'amount')::numeric val) t",
        "SELECT SUM((p.*).amount * 2) FROM web_order_line p",
    ],
)
def test_qualified_star_in_correlated_expressions_is_protected(sql: str) -> None:
    assert _check(sql)
    assert _check(sql, RULE.model_copy(update={"blocked": True}))
