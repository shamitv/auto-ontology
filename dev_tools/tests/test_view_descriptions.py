# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""A view's role must follow its scoped inputs independently of aliases."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from dev_tools.tests.test_documentation_views import observe
from py_ontology.documentation import review


def _reviewer(monkeypatch: pytest.MonkeyPatch, accepted: str) -> Mock:
    model = Mock()
    model.invoke.return_value = SimpleNamespace(content=accepted, usage_metadata={})
    monkeypatch.setattr(review, "get_llm_client", lambda **kwargs: model)
    return model


@pytest.mark.parametrize("op", ["UNION", "UNION ALL"])
def test_distinct_branch_labels_explain_source_without_literals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, op: str
) -> None:
    evidence = observe(
        tmp_path / "teams.sqlite",
        f"""
        CREATE TABLE visitors(value TEXT);
        CREATE TABLE members(value TEXT);
        CREATE VIEW people AS
          SELECT 'hidden-a' AS category, 'hidden-c' AS extra, value FROM visitors
          {op}
          SELECT 'hidden-b', 'hidden-c', value FROM members;
        """,
    )["people"]
    packet = dict(
        slots=dict(T="", C0="category", C1="extra", C2="value"), evidence=evidence
    )
    model = _reviewer(monkeypatch, '{"T":true,"C0":true,"C1":true,"C2":true}')
    docs = review.describe(review.Author(), packet)
    assert "distinguishing rows from visitors and members" in docs["C0"]["text"]
    assert all("distinguishing" not in docs[k]["text"] for k in ("C1", "C2"))
    assert "distinct_branch_labels" in str(model.invoke.call_args)
    assert "hidden-" not in str((packet, docs, model.invoke.call_args))


def test_project_only_unchanged_values_through_renamed_views_and_ctes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from py_ontology.documentation import view_review

    facts = observe(
        tmp_path / "parts.db",
        """
        CREATE TABLE reading(signal REAL);
        WITH RECURSIVE nums(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM nums WHERE n < 15)
        INSERT INTO reading SELECT n FROM nums;
        CREATE VIEW exposed AS SELECT signal AS stream, signal*100 AS scaled FROM reading;
        CREATE VIEW grading AS
            WITH x AS (SELECT stream AS raw, scaled, stream*100 AS altered FROM exposed)
            SELECT raw AS reading, scaled, altered, raw*100 AS amount FROM x;
        """,
    )["grading"]
    origin = facts["C0"]["lineage"]["origins"][0]
    meaning = "Fraction of capacity used at the sensor"
    roles = {"reading.0": (origin, meaning)}
    assert view_review.projection_roles(facts, roles) == {"C0": meaning}
    # An old binding with a now different column must not supply meaning.
    assert not view_review.projection_roles(
        facts, {"reading.0": (dict(origin, column="another"), meaning)}
    )
    packet = dict(
        slots=dict(T="", C0="reading", C1="scaled", C2="altered", C3="amount"),
        evidence=facts,
        source_roles=view_review.projection_roles(facts, roles),
    )
    model = _reviewer(monkeypatch, '{"T":true,"C0":true,"C1":true,"C2":true,"C3":true}')
    docs = review.describe(review.Author(), packet)
    assert docs["C0"]["text"] == f"{meaning} (from exposed.stream)."
    assert docs["C0"]["basis"] == "inferred"
    assert all(meaning not in docs[key]["text"] for key in ("C1", "C2", "C3"))
    assert "reading.0" not in str(model.invoke.call_args)
    model.invoke.return_value.content = (
        '{"T":true,"C0":false,"C1":true,"C2":true,"C3":true}'
    )
    withheld = review.describe(review.Author(), packet)
    assert withheld["C0"]["status"] == "unresolved" and not withheld["C0"]["text"]


def test_resume_roles_require_fresh_reviewed_fields_and_exclude_private_edits() -> None:
    from py_ontology.documentation import provider, view_review

    table = provider.Relation(
        "t", "main", "gauge", "gauge", "table", {"pulse": "x"}, ()
    )
    scope = provider.Scope("lake", "test", {"t": table}, ())
    source = dict(
        T=dict(table="gauge"),
        C0=dict(field="pulse", coverage="full", rows=5, nulls=1, blanks=0),
    )
    definition = dict(
        target_id="x",
        name="pulse",
        text="Impulse intensity. Some rows in this snapshot have no value here.",
        kind="column",
        stale=False,
        protected=False,
        status="reviewed",
        basis="inferred",
        decision=None,
    )

    def roles(**changes: object) -> dict:
        batch = dict(
            table_id="t", evidence=source, proposals=[dict(definition, **changes)]
        )
        return view_review.source_roles(scope, [batch])

    assert roles() == {"x": (table.reference("pulse"), "Impulse intensity")}
    for change in [
        dict(text="Unique identifier."),
        dict(decision="edit", text="An owner note."),
        dict(decision="reject"),
        dict(decision="restore"),
        dict(status="unresolved"),
        dict(status="withheld"),
        dict(protected=True),
        dict(stale=True),
        dict(target_id="old"),
    ]:
        assert not roles(**change)
    source["C0"]["withheld"] = "restricted input"
    assert not roles()


@pytest.mark.parametrize(
    "change", ["edit", "reject", "restore", "external", "approve", "published"]
)
def test_resume_after_base_checkpoint_supplies_role_to_view_reviewer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    from contextlib import closing
    import sqlite3

    from auto_ontology.dal import documentation as dal, schema as s
    from auto_ontology.dal.session import store
    from dev_tools.tests.test_documentation_pipeline import _describe, _seed
    from dev_tools.tests.test_local_jobs import settings
    from py_ontology import _jobs
    from py_ontology._storage import open_storage
    from py_ontology.documentation import pipeline, policy

    source = tmp_path / "station.sqlite"
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    config = settings(directory, "sqlite://" + str(source))
    with open_storage(directory), closing(_jobs.Coordinator(config)) as jobs:
        _seed(source)
        with closing(sqlite3.connect(source)) as conn:
            conn.executescript("""
            WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<15)
              INSERT INTO point SELECT n FROM seq;
            CREATE VIEW readings AS SELECT code AS measurement FROM point;
            """)
        save = store().query_write
        save(
            s.catalog_table.insert().values(
                id="v", name="readings", schema_id="s", table_type="view"
            )
        )
        save(
            s.catalog_column.insert().values(
                id="m", name="measurement", table_id="v", data_type="text"
            )
        )
        jobs.load()
        options = policy.Policy(True, False, "revision")
        with closing(jobs.jobs["station"].source.open()) as db:
            with monkeypatch.context() as first:

                def interrupted(author: review.Author, packet: dict) -> dict:
                    if "view" in packet["evidence"]["T"]:
                        raise InterruptedError()
                    return _describe(author, packet)

                first.setattr(review, "describe", interrupted)
                pipeline.generate(db, options)
            run = dal.read("station")["run"]
            assert run["done"] == ["p"] and run["status"] == "partial"

            model = _reviewer(monkeypatch, '{"T":true,"C0":true}')
            monkeypatch.setattr(pipeline, "generate_concepts", Mock())
            pipeline.generate(db, options)
            completed = dal.read("station")
            assert completed["run"]["id"] == run["id"]
            assert completed["run"]["status"] == "complete"
            assert "Observation code (from point.code)." in str(model.invoke.call_args)
            assert "observation-one" not in str(model.invoke.call_args)
            assert "_role_source" not in str(completed)

            def item(target: str) -> dict:
                return next(
                    entry
                    for batch in dal.read("station")["tables"]
                    for entry in batch["proposals"]
                    if entry["target_id"] == target
                )

            def decide(target: str, action: str) -> None:
                dal.decide(
                    "station",
                    target,
                    action=action,
                    actor="owner",
                    version=item(target)["version"],
                    text="Updated role.",
                )

            version = item("m")["version"]
            if change == "external":
                save(
                    s.catalog_column.update()
                    .where(s.catalog_column.c.id == "c")
                    .values(description="Changed.")
                )
            elif change == "published":
                decide("m", "approve")
                decide("c", "reject")
                assert not item("m")["stale"]
                decide("m", "restore")
            else:
                if change == "restore":
                    decide("c", "approve")
                decide("c", change)
            if change == "approve":
                assert not item("m")["stale"]
                decide("m", "approve")
            else:
                assert item("m")["stale"]
                with pytest.raises(dal.Conflict, match="changed proposal"):
                    dal.decide(
                        "station", "m", actor="owner", action="approve", version=version
                    )


def test_reviewer_receives_grain_only_for_key_checked_joins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = observe(
        tmp_path / "log.sqlite",
        """
        CREATE TABLE device(id INTEGER PRIMARY KEY, prefix TEXT);
        CREATE TABLE reading(value REAL, device INTEGER, label TEXT);
        CREATE VIEW qualified AS SELECT r.value FROM device d JOIN reading r ON r.device=d.id;
        CREATE VIEW loose AS SELECT r.value FROM device d JOIN reading r ON r.label=d.prefix;
        CREATE VIEW optional AS SELECT r.value FROM device d LEFT JOIN reading r ON r.device=d.id;
        """,
    )
    model = _reviewer(monkeypatch, '{"T":true,"C0":true}')
    for name in ("qualified", "loose", "optional"):
        packet = dict(slots=dict(T="", C0="value"), evidence=data[name])
        review.describe(review.Author(), packet)
        content = model.invoke.call_args.args[0][-1].content
        if name == "qualified":
            assert '"key_join_source":"reading"' in content
        else:
            assert "key_join_source" not in content


def test_key_join_does_not_guarantee_uniqueness_under_sqlite_coercion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "codes.sqlite"
    data = observe(
        path,
        """
        CREATE TABLE files(idx INTEGER);
        INSERT INTO files VALUES (1);
        CREATE TABLE labels(key TEXT PRIMARY KEY);
        INSERT INTO labels VALUES ('01'),('1'),('1.0');
        CREATE VIEW combined AS SELECT f.idx FROM files f JOIN labels l ON f.idx = l.key;
    """,
    )
    assert data["combined"]["T"]["rows"] == 3
    model = _reviewer(monkeypatch, '{"T":true,"C0":true}')
    review.describe(
        review.Author(), dict(slots=dict(T="", C0="idx"), evidence=data["combined"])
    )
    prompt, content = model.invoke.call_args.args[0]
    assert (
        "Type coercion" in prompt.content and "at most one result" not in prompt.content
    )
    assert '"key_join_source":"files"' in content.content


def test_source_row_wording_stops_at_a_change_in_grain(tmp_path: Path) -> None:
    from py_ontology.documentation import view_review

    tables = observe(
        tmp_path / "stages.db",
        """
        CREATE TABLE event(batch INTEGER, weight REAL);
        CREATE VIEW batches AS SELECT batch, sum(weight) AS total FROM event GROUP BY batch;
        CREATE VIEW codes AS SELECT DISTINCT batch FROM event;
        CREATE VIEW report AS SELECT batch AS batch_number FROM batches;
        CREATE VIEW nested AS WITH c AS (SELECT DISTINCT batch FROM event)
          SELECT batch FROM c;
    """,
    )
    wording = "Identifier of the batch this individual event belongs to."
    for name in ("batches", "codes", "report", "nested"):
        facts = tables[name]
        field = facts["C0"]
        (origin,) = field["lineage"]["origins"]
        assert origin["column"] == "batch" and origin["table"] == "event"
        assert not view_review.projection_roles(
            facts, {origin["column_id"]: (origin, wording)}
        )
    assert "used to group" in view_review._draft("C0", tables["batches"]["C0"])
