# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Event-time matching, documented daily coverage and logical arrival order."""

from __future__ import annotations

from .checks import Calendar, Effective, Replay
from .compiler import Query, complete
from .reconcile import project, key_names


def effective(q: Query, check: Effective) -> None:
    events, versions = check.left, check.right
    ekeys = q.cols(events.table, events.keys)
    vkeys = q.cols(versions.table, versions.keys)
    at = q.col(events.table, check.event_time)
    if check.time_basis == "utc_day":
        at = f"({at} AT TIME ZONE 'UTC')::date"
    start, end = q.cols(versions.table, [check.start, check.end])
    if bool(check.observed) != bool(check.expected):
        raise ValueError("Both version values required")
    observed = q.col(events.table, check.observed) if check.observed else "true"
    expected = q.col(versions.table, check.expected) if check.expected else "true"
    names = ",".join(key_names(events))
    q.add(f"""WITH events AS (
        SELECT {project(ekeys)},row_number() OVER() AS event_id,{at} AS moment,
            {complete(ekeys)} AND {at} IS NOT NULL AS valid,{observed} AS seen
        FROM {q.table(events.table)}
    ), versions AS (
        SELECT {project(vkeys)}, {start} AS lo, {end} AS hi, {expected} AS wanted
        FROM {q.table(versions.table)} WHERE {complete(vkeys)}
    ), intervals AS (
        SELECT *,max(coalesce(hi,'infinity')) OVER (
            PARTITION BY {names} ORDER BY lo,hi ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS prior_end FROM versions WHERE lo IS NOT NULL AND (hi IS NULL OR lo<hi)
    ), hits AS (
        SELECT event_id,valid,count(lo) AS n, bool_or(seen IS DISTINCT FROM wanted) AS differs
        FROM events e LEFT JOIN versions v ON
            {" AND ".join("e." + k + "=v." + k for k in key_names(events))}
            AND lo<=moment AND (hi IS NULL OR moment<hi)
        GROUP BY event_id,valid
    ) SELECT jsonb_build_object(
        'events',count(*),'excluded',count(*) FILTER(WHERE NOT valid),
        'uncovered',count(*) FILTER(WHERE valid AND n=0),
        'single',count(*) FILTER(WHERE valid AND n=1),
        'multiple',count(*) FILTER(WHERE valid AND n>1),
        'disagreements',count(*) FILTER(WHERE valid AND n=1 AND differs),
        'invalid_intervals',(SELECT count(*) FROM versions WHERE lo IS NULL OR hi<=lo),
        'overlaps',(SELECT count(*) FROM intervals WHERE prior_end>lo),
        'gaps',(SELECT count(*) FROM intervals WHERE prior_end<lo))
    FROM hits""")


def calendar(q: Query, check: Calendar) -> None:
    if not 0 <= (check.through - check.since).days <= 3660:
        raise ValueError("Invalid calendar range")
    entities, observations = check.left, check.right
    a = q.cols(entities.table, entities.keys)
    b = q.cols(observations.table, observations.keys)
    start = q.col(entities.table, check.feed_start)
    lower = q.bind(check.since) + "::date"
    upper = q.bind(check.through) + "::date"
    end = q.col(entities.table, check.feed_end) if check.feed_end else "NULL::date"
    day = q.col(observations.table, check.day)
    zero = (
        q.col(observations.table, observations.amount) + "=0"
        if observations.amount
        else "false"
    )
    keys = ",".join(key_names(entities))
    q.add(f"""WITH windows AS (
        SELECT {project(a)},greatest({lower},{start}) AS lo,least({upper},{end}) AS hi
        FROM {q.table(entities.table)} WHERE {start} IS NOT NULL AND {complete(a)}
    ), expected AS (
        SELECT DISTINCT {keys},lo+i AS day FROM windows
        CROSS JOIN LATERAL generate_series(0,hi-lo) AS series(i)
    ), observed AS (
        SELECT {project(b)},{day} AS day,count(*) AS n,bool_or({zero}) AS measured_zero
        FROM {q.table(observations.table)}
        WHERE {day} BETWEEN {lower} AND {upper} AND {complete(b)}
        GROUP BY {",".join(b)},{day}
    ) SELECT jsonb_build_object('expected',count(*),
        'missing',count(*) FILTER(WHERE n IS NULL),
        'first_missing',min(day) FILTER(WHERE n IS NULL),
        'last_missing',max(day) FILTER(WHERE n IS NULL),
        'measured_zero',count(*) FILTER(WHERE measured_zero))
        FROM expected LEFT JOIN observed USING ({keys},day)""")


def replay(q: Query, check: Replay) -> None:
    messages, arrivals = check.left, check.right
    a = q.cols(messages.table, messages.keys)
    b = q.cols(arrivals.table, arrivals.keys)
    stream = q.cols(messages.table, check.stream)
    seq = q.col(messages.table, check.sequence)
    at = q.col(arrivals.table, check.arrived_at)
    keys = ",".join(key_names(messages))
    q.add(f"""WITH logical AS (
        SELECT {project(a)},dense_rank() OVER(ORDER BY {",".join(stream)}) AS stream_no,
            {seq} AS seq,count(*) OVER(PARTITION BY {",".join(a)}) AS copies
        FROM {q.table(messages.table)}
        WHERE {complete(a)} AND {complete(stream)} AND {seq} IS NOT NULL
    ), arrivals AS (
        SELECT {project(b)},min({at}) AS first_at,count(*) AS n
        FROM {q.table(arrivals.table)} WHERE {complete(b)} GROUP BY {",".join(b)}
    ), ordered AS (
        SELECT *,lag(first_at) OVER(PARTITION BY stream_no ORDER BY seq) AS previous_at,
            count(*) OVER(PARTITION BY stream_no,seq) AS positions
        FROM logical JOIN arrivals USING ({keys}) WHERE copies=1
    ) SELECT jsonb_build_object(
        'logical',(SELECT count(*) FROM logical WHERE copies=1),
        'replays',(SELECT coalesce(sum(n-1),0) FROM arrivals),
        'ambiguous_ids',(SELECT count(*) FROM logical WHERE copies>1),
        'unreceived',(SELECT count(*) FROM logical LEFT JOIN arrivals USING ({keys}) WHERE n IS NULL),
        'ambiguous_sequence',count(*) FILTER(WHERE positions>1),
        'out_of_order',count(*) FILTER(WHERE first_at<previous_at AND positions=1))
    FROM ordered""")
