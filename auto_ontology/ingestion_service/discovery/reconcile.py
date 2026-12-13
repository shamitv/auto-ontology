# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Independent totals, signed and absolute residuals, historical transitions."""

from __future__ import annotations

from .checks import History, Reconcile, Side
from .compiler import Query, complete, measure, present


def key_names(side: Side) -> list[str]:
    return [f"k{i}" for i in range(len(side.keys))]


def project(cols: list[str]) -> str:
    return ",".join(f"{col} AS k{i}" for i, col in enumerate(cols))


def aggregate(
    q: Query, side: Side, deduction: str | None = None, *, dual: bool = False
) -> str:
    cols = q.cols(side.table, side.keys)
    amount = measure(q.col(side.table, side.amount))
    unit = q.guard_units(side)
    extra = ""
    if deduction:
        net = f"({amount} - {measure(q.col(side.table, deduction))})"
        if dual:
            extra = f",CASE WHEN count({net})=count(*) THEN sum({net}) END AS adjusted"
        else:
            amount = net
    return f"""SELECT {project(cols)},count(*) AS n,{complete(cols)} AS ok,
        CASE WHEN count({amount})=count(*) THEN sum({amount}) END AS total,
        CASE WHEN bool_and({present(unit)}) AND count(DISTINCT {unit})=1 THEN min({unit}) END AS basis
        {extra} FROM {q.table(side.table)} GROUP BY {",".join(cols)}"""


def compare(q: Query, check: Reconcile) -> None:
    left, right = check.left, check.right
    hist = isinstance(check, History)
    if hist and left.table == right.table:
        raise ValueError("History requires independent controls")
    if (left.table, left.amount) == (right.table, right.amount):
        raise ValueError("Cannot reconcile a measure against itself")
    keys = key_names(left)
    using = " USING (" + ",".join(keys) + ")"
    lhs = aggregate(q, left, check.adjustment if hist else None, dual=hist)
    rhs = aggregate(q, right, check.right_deduction)
    ctes = f"lhs AS ({lhs}),rhs AS ({rhs})"
    source = "lhs l FULL OUTER JOIN rhs r" + using
    match = "l.ok AND r.ok AND l.basis=r.basis AND l.total IS NOT NULL AND r.total IS NOT NULL"
    observed = "r.total"
    if check.subtract:
        sub = check.subtract
        if len(sub.keys) != len(keys) or sub.table in (left.table, right.table):
            raise ValueError("Independent adjustment at common grain required")
        ctes += f", deductions AS ({aggregate(q, sub)})"
        source += " FULL OUTER JOIN deductions d" + using
        match += " AND d.ok AND d.basis=l.basis AND d.total IS NOT NULL"
        observed = "(r.total-d.total)"
    extra = ""
    if hist:
        if (
            check.issuer == check.day
            or check.day not in left.keys
            or check.issuer not in left.keys
        ):
            raise ValueError("History requires source and local date in the grain")
        issuer, day = (keys[left.keys.index(c)] for c in (check.issuer, check.day))
        match += " AND l.adjusted IS NOT NULL"
        extra = f""",dense_rank() OVER (ORDER BY {issuer},l.basis) AS segment,
            {day}::date AS day,l.adjusted-{observed} AS adjusted_error"""
    ctes += f""",events AS (SELECT ({match}) IS TRUE AS eligible,
        l.n IS NULL AS missing_left,r.n IS NULL AS missing_right,
        l.basis AS basis,l.total-{observed} AS error {extra}
        FROM {source})"""
    counts = """'population',count(*),'eligible',count(*) FILTER(WHERE eligible),
        'missing_left',count(*) FILTER(WHERE missing_left),
        'missing_right',count(*) FILTER(WHERE missing_right),
        'excluded',count(*) FILTER(WHERE NOT eligible)"""
    if not hist:
        q.add(f"""WITH {ctes} SELECT jsonb_build_object({counts},
            'violations',count(*) FILTER(WHERE eligible AND error<>0),
            'signed_error',CASE WHEN count(DISTINCT basis) FILTER(WHERE eligible)=1
                THEN (sum(error) FILTER(WHERE eligible))::text END,
            'absolute_error',CASE WHEN count(DISTINCT basis) FILTER(WHERE eligible)=1
                THEN (sum(abs(error)) FILTER(WHERE eligible))::text END,
            'agrees',count(*)>0 AND bool_and(eligible AND error=0))
            FROM events""")
        return
    # Keep conflicts and controls separate. A day with no informative event
    # gives no evidence about which side of the transition it belongs on.
    q.add(f"""WITH {ctes},days AS (
        SELECT segment,day,count(*) AS n,
            count(*) FILTER(WHERE error=0 AND adjusted_error=0) AS controls,
            count(*) FILTER(WHERE error=0 AND adjusted_error<>0) AS original,
            count(*) FILTER(WHERE error<>0 AND adjusted_error=0) AS adjusted,
            count(*) FILTER(WHERE error<>0 AND adjusted_error<>0) AS neither
        FROM events WHERE eligible GROUP BY segment,day
    ), informative AS (
        SELECT *, CASE WHEN original>0 AND adjusted=0 AND neither=0 THEN 'original'
            WHEN adjusted>0 AND original=0 AND neither=0 THEN 'subtract'
            ELSE 'conflict' END AS reading
        FROM days WHERE original+adjusted+neither>0
    ), changes AS (
        SELECT *,CASE WHEN lag(reading) OVER(PARTITION BY segment ORDER BY day)=reading
            THEN 0 ELSE 1 END AS changed FROM informative
    ), numbered AS (
        SELECT *,sum(changed) OVER(PARTITION BY segment ORDER BY day) AS seq FROM changes
    ), spans AS (
        SELECT segment,reading,min(day) AS first_support,max(day) AS last_support,
            sum(original+adjusted+neither) AS informative_count
        FROM numbered GROUP BY segment,seq,reading
    ), ranges AS (
        SELECT *, lag(last_support) OVER(PARTITION BY segment ORDER BY first_support) AS previous_support
        FROM spans
    ) SELECT jsonb_build_object({counts},
        'controls',(SELECT coalesce(sum(controls),0) FROM days),
        'span_count',(SELECT count(*) FROM ranges),
        'spans',CASE WHEN (SELECT count(*) FROM ranges)<=100 THEN
            (SELECT coalesce(jsonb_agg(to_jsonb(z) ORDER BY segment,first_support),'[]'::jsonb) FROM ranges z) END)
        FROM events""")
