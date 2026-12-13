# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Independent totals, signed and absolute residuals, historical transitions."""

from __future__ import annotations

from typing import Any
from .checks import History, Reconcile, Side, Promotion, Inventory, Allocation
from .compiler import Query, complete, measure, present


def key_names(side: Side) -> list[str]:
    return [f"k{i}" for i in range(len(side.keys))]


def project(cols: list[str]) -> str:
    return ",".join(f"{col} AS k{i}" for i, col in enumerate(cols))


def aggregate(
    q: Query,
    side: Side,
    deduction: str | None = None,
    *,
    dual: bool = False,
    date_id: str | None = None,
) -> str:
    cols = q.cols(side.table, side.keys)
    amount = measure(q.col(side.table, side.amount))
    unit = q.guard_units(side)
    extra = ""
    if date_id:
        extra = f",min(date_trunc('month',{q.col(side.table, date_id)})) AS first_month,max(date_trunc('month',{q.col(side.table, date_id)})) AS last_month"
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
    if (
        bool(check.left_date) != bool(check.right_date)
        or hist
        and (check.left_date or check.reverse_right)
    ):
        raise ValueError("Reporting period comparison requires two date bindings")
    lhs = aggregate(
        q, left, check.adjustment if hist else None, dual=hist, date_id=check.left_date
    )
    rhs = aggregate(q, right, check.right_deduction, date_id=check.right_date)
    ctes = f"lhs AS ({lhs}),rhs AS ({rhs})"
    source = "lhs l FULL OUTER JOIN rhs r" + using
    match = "l.ok AND r.ok AND l.basis=r.basis AND l.total IS NOT NULL AND r.total IS NOT NULL"
    observed = "(-r.total)" if check.reverse_right else "r.total"
    if check.subtract:
        sub = check.subtract
        if len(sub.keys) != len(keys) or sub.table in (left.table, right.table):
            raise ValueError("Independent adjustment at common grain required")
        ctes += f", deductions AS ({aggregate(q, sub)})"
        source += " FULL OUTER JOIN deductions d" + using
        match += " AND d.ok AND d.basis=l.basis AND d.total IS NOT NULL"
        observed = f"({observed}-d.total)"
    extra = ""
    periods = ""
    if check.left_date:
        match += " AND l.first_month IS NOT NULL AND r.first_month IS NOT NULL"
        extra = ",l.first_month AS first_l,l.last_month AS last_l,r.first_month AS first_r,r.last_month AS last_r,l.total AS original"
        periods = """,'shifted_periods',count(*) FILTER(WHERE eligible AND (first_l<>first_r OR last_l<>last_r)),
            'shifted_amount',CASE WHEN count(DISTINCT basis) FILTER(WHERE eligible)=1
                THEN (sum(original) FILTER(WHERE eligible AND (first_l<>first_r OR last_l<>last_r)))::text END"""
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
            'agrees',count(*)>0 AND bool_and(eligible AND error=0) {periods})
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


def promotion(q: Query, check: Promotion) -> None:
    lines, codes = check.left, check.right
    a = q.cols(lines.table, lines.keys)
    b = q.cols(codes.table, codes.keys)
    discount = measure(q.col(lines.table, lines.amount))
    code = q.col(codes.table, check.code)
    marker = q.bind(check.explicit_none)
    q.add(f"""WITH lines AS (
        SELECT {project(a)}, {discount} AS discount FROM {q.table(lines.table)} WHERE {complete(a)}
    ), codes AS (
        SELECT {project(b)},count(*) AS n,min({code}::text) AS code FROM {q.table(codes.table)}
        WHERE {complete(b)} GROUP BY {",".join(b)}
    ), classified AS (
        SELECT discount,CASE WHEN n IS NULL THEN 'absent' WHEN n>1 THEN 'multiple'
            WHEN code IS NULL THEN 'null' WHEN code ~ '^[[:space:]]*$' THEN 'blank'
            WHEN code={marker} THEN 'explicit_none' ELSE 'named' END AS category
        FROM lines LEFT JOIN codes USING ({",".join(key_names(lines))})
    ), populations AS (
        SELECT category,count(*) AS eligible,count(discount) AS observed,
            count(*) FILTER(WHERE discount>0) AS positive,count(*) FILTER(WHERE discount=0) AS zero,
            count(*) FILTER(WHERE discount<0) AS negative FROM classified GROUP BY category
    ) SELECT coalesce(jsonb_object_agg(category,to_jsonb(p)-'category'),'{{}}'::jsonb) FROM populations p""")


def inventory(q: Query, check: Inventory) -> None:
    balances, moves = check.left, check.right
    bk = q.cols(balances.table, balances.keys)
    mk = q.cols(moves.table, moves.keys, "raw_move")
    closing = measure(q.col(balances.table, balances.amount))
    day = q.col(balances.table, check.close_day)
    time = q.col(moves.table, check.movement_time, "raw_move")
    delta = measure(q.col(moves.table, moves.amount, "raw_move"))
    unit = q.guard_units(balances)
    movement_unit = q.guard_units(moves, "raw_move")
    zone = q.bind(check.zone)
    join = ""
    if check.mapping:
        binding = check.mapping
        if len(binding.keys) != 1:
            raise ValueError("One lookup key required")
        key = q.col(binding.table, binding.keys[0])
        output = q.col(binding.table, check.mapped_id)
        join = f""" LEFT JOIN (SELECT {key} AS input,min({output}) AS mapped
            FROM {q.table(binding.table)} GROUP BY {key} HAVING count(*)=1) lookup
            ON {mk[-1]}=lookup.input"""
        mk[-1] = "lookup.mapped"
    names = ",".join(key_names(balances))
    match = " AND ".join(f"m.{k}=b.{k}" for k in key_names(balances))
    q.add(f"""WITH closing AS (
        SELECT {project(bk)},{day} AS day,{unit} AS basis,
            CASE WHEN count(*)=1 THEN min({closing}) END AS quantity
        FROM {q.table(balances.table)} WHERE {complete(bk)} AND {day} IS NOT NULL
        GROUP BY {",".join(bk)},{day},{unit}
    ), observed AS (
        SELECT *, lag(quantity) OVER w AS opening,lag(day) OVER w AS prior
        FROM closing WINDOW w AS (PARTITION BY {names},basis ORDER BY day)
    ), movements AS (
        SELECT {project(mk)},({time} AT TIME ZONE {zone})::date AS day,
            {delta} AS delta,{movement_unit} AS basis,({complete(mk)}) AS valid
        FROM {q.table(moves.table)} raw_move {join}
    ), totals AS (
        SELECT b.{",b.".join(key_names(balances))},b.day,b.basis,b.prior,
            CASE WHEN count(m.day)=count(m.delta) THEN b.opening+coalesce(sum(m.delta),0)-b.quantity END AS error
        FROM observed b LEFT JOIN movements m ON {match} AND b.basis=m.basis AND m.valid
            AND m.day>b.prior AND m.day<=b.day
        WHERE b.prior IS NOT NULL AND {present("b.basis")}
        GROUP BY b.{",b.".join(key_names(balances))},b.day,b.prior,b.basis,b.quantity,b.opening
    ) SELECT jsonb_build_object('intervals',count(*),'eligible',count(error),
        'unmapped',(SELECT count(*) FROM movements WHERE NOT valid OR day IS NULL),
        'gaps',count(*) FILTER(WHERE day-prior>1),
        'violations',count(*) FILTER(WHERE error<>0),
        'signed_error',CASE WHEN count(DISTINCT basis)=1 THEN sum(error)::text END,
        'absolute_error',CASE WHEN count(DISTINCT basis)=1 THEN sum(abs(error))::text END)
        FROM totals""")


def allocation(q: Query, check: Allocation) -> None:
    """Construct two feasible allocations, ordered by line ID, inside PostgreSQL."""
    lines, payments = check.left, check.right
    if (
        lines.table == payments.table
        or check.reverse_right
        or check.left_date
        or check.right_date
    ):
        raise ValueError("Independent basket settlements required")
    cols = q.cols(lines.table, lines.keys)
    unit = q.guard_units(lines)
    line = q.col(lines.table, check.line_id)
    amount = measure(q.col(lines.table, lines.amount))
    discount = q.col(lines.table, check.discount)
    paid = aggregate(q, payments, check.right_deduction)
    keys = ",".join(key_names(lines))
    join = ""
    observed = "r.total"
    if check.subtract:
        sub = check.subtract
        if len(sub.keys) != len(lines.keys) or sub.table in (
            lines.table,
            payments.table,
        ):
            raise ValueError("Expected tax at the basket grain")
        join = f" JOIN ({aggregate(q, sub)}) t USING ({keys})"
        observed = "CASE WHEN t.basis=l.basis AND t.ok THEN r.total-t.total END"
    q.add(f"""WITH lines AS (
        SELECT {project(cols)}, min({unit}) AS basis,
            sum({amount})-coalesce(sum({measure(discount)}),0) AS subtotal,
            (array_agg({amount} ORDER BY {line}) FILTER(WHERE {discount} IS NULL)) AS capacities
        FROM {q.table(lines.table)}
        WHERE {complete(cols)}
        GROUP BY {",".join(cols)}
        HAVING count(*) FILTER(WHERE {discount} IS NULL)=2
            AND count(DISTINCT {line})=count(*) AND count({amount})=count(*)
            AND count({discount})=count({measure(discount)})
            AND count(DISTINCT {unit})=1 AND bool_and({present(unit)})
    ), settlements AS ({paid}), evidence AS (
        SELECT capacities, {observed} AS net, subtotal-({observed}) AS remaining
        FROM lines l JOIN settlements r USING ({keys}) {join} WHERE r.ok AND l.basis=r.basis
    ), bounds AS (
        SELECT *,greatest(0,remaining-capacities[2]) AS lo,least(capacities[1],remaining) AS hi
        FROM evidence WHERE remaining IS NOT NULL
    ) SELECT jsonb_build_object('population',(SELECT count(*) FROM lines),
        'eligible',count(*),'two_solutions',count(*) FILTER(WHERE lo<hi),
        'impossible',count(*) FILTER(WHERE lo>hi),
        'net',CASE WHEN count(*)=1 THEN min(net)::text END,
        'unallocated',CASE WHEN count(*)=1 THEN min(remaining)::text END,
        'solutions',CASE WHEN count(*)=1 AND bool_and(lo<hi) THEN jsonb_build_array(
            jsonb_build_array(min(lo)::text,min(remaining-lo)::text),
            jsonb_build_array(min(hi)::text,min(remaining-hi)::text)) END)
        FROM bounds""")


def witnesses(data: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    solutions = data.pop("solutions")
    alternatives = []
    if solutions and data["population"] == 1:
        data.update(
            state="ambiguous",
            limitation="line_allocation_not_identifiable",
            basket="supported",
        )
        for amounts in solutions:
            alternatives.append(
                dict(
                    origin="predefined",
                    formula={"operation": "allocate", "line_discounts": amounts},
                    verdict="ambiguous",
                    evidence={
                        "basket_net": data["net"],
                        "remaining": data["unallocated"],
                    },
                )
            )
    else:
        data.update(
            state="contradicted" if data["impossible"] else "insufficient_evidence"
        )
    return data, alternatives


def reporting_policies(
    check: Reconcile, data: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Different reporting dates answer different questions, even on matching events."""
    if not data["shifted_periods"]:
        return data, []
    data.update(state="ambiguous", limitation="reporting_basis_required")
    return data, [
        dict(
            origin="predefined",
            formula={"operation": "report_by_month", "date": date},
            verdict="ambiguous",
            evidence={
                key: data[key]
                for key in ("eligible", "excluded", "shifted_periods", "shifted_amount")
            },
        )
        for date in (check.left_date, check.right_date)
    ]
