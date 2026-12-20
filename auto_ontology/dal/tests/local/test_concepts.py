# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Glossary publication, dependency and access invariants in packaged SQLite."""

from pathlib import Path
from typing import Any
from unittest.mock import patch, Mock
from py_ontology.documentation.review import Author

import pytest

from sqlalchemy import select

from auto_ontology.dal import application as app, local_migrations, session
from auto_ontology.dal import concepts, documentation as docs, schema as s
from auto_ontology.dal.session import store
from auto_ontology.dal.tests.local.test_documentation import _seed, source as source
from py_ontology.documentation.concepts import generate
from py_ontology._storage import open_storage


def test_concepts_upgrade_preserves_previous_approvals(tmp_path: Path) -> None:
    with session.local_store(tmp_path / "ontology.sqlite3") as engine:
        local_migrations.upgrade(engine, "local_009_provenance")
        _seed()
        store().query_write(
            app.documentation_decisions.insert().values(
                database_id="db",
                generation=1,
                target_id="plan",
                version="first",
                event={"action": "approve"},
            )
        )
    with open_storage(tmp_path):
        read = store().query_read
        assert not read(select(app.documentation_concepts))
        assert not read(select(app.concept_revisions))
        assert not read(select(app.concept_imports))
        assert read(select(app.documentation_decisions))[0]["version"] == "first"


def _generate(text: str = "A record of a scheduled event.") -> None:
    run = docs.start("example", revision="v2", refresh=True)
    for table in ("entry", "plan"):
        docs.checkpoint(
            run["id"],
            table,
            proposals=[
                dict(
                    target_id=table,
                    text=text if table == "entry" else "A schedule.",
                    status="reviewed",
                ),
                dict(
                    target_id=table + "-col",
                    text="The schedule code.",
                    status="reviewed",
                ),
            ],
            evidence={
                "T": dict(table=table, rows=12),
                "C0": dict(field="code", all_value_counts=["private"]),
                "L0": dict(
                    child="entry",
                    reference="code",
                    parent="plan",
                    target="code",
                    matched_child_rows=12,
                ),
            },
            rules=[],
        )
    author = Author()

    def review(packet: dict, *, review: bool):
        assert review and packet["concepts"] and "private" not in str(packet)
        author.usage["reviews"] += 1
        return {k: Mock(decision="accept") for k in packet["slots"]}

    with patch.object(author, "ask", side_effect=review) as ask:
        generate("example", run["id"], author)
        generate("example", run["id"], author)
        assert ask.call_count == 1
        assert docs.read("example")["run"]["usage"]["reviews"] == 1
    docs.finish(run["id"])


def _item(target: str = "entry") -> dict:
    return next(
        row
        for row in concepts.read("example", admin=True)
        if row["id"] == concepts.identity("db", target)
    )


def _decide(row: dict, action: str, **extra: Any) -> None:
    concepts.decide(
        "example",
        row["id"],
        actor="owner",
        action=action,
        reason="checked",
        version=row["version"],
        published_version=row["published_version"],
        **extra,
    )


def test_revisions_survive_refresh_and_restart(source: Path, tmp_path: Path) -> None:
    with open_storage(tmp_path):
        _seed()
        _generate()
        assert concepts.read("example", admin=False) == []
        assert "private" not in str(concepts.read("example", admin=True))
        first = _item()
        assert len(first["history"]) == 1
        link = first["proposed"]["links"][1]
        assert (link["role"], link["table"], link["via"]) == (
            "related_to",
            "plan",
            "code",
        )
        _decide(first, "approve")
        with pytest.raises(docs.Conflict):
            _decide(first, "reject")
        viewer = concepts.read("example", admin=False)
        assert len(viewer) == 1 and viewer[0].keys() == {"id", "published"}
        assert viewer[0]["published"]["links"][1]["concept_id"] is None
        _decide(_item("plan-col"), "approve")
        assert _item()["published"]["links"][1]["concept_id"] == link["concept_id"]
        _generate("A different definition.")
        assert _item()["published"] == first["proposed"]
        _decide(_item(), "reject")
        _generate("A different definition.")
        assert _item()["decision"] == "reject"
        assert _item()["published"] == first["proposed"]
        for invalid in ([1], [0, 1, 2], [], [0, 0]):
            with pytest.raises(ValueError):
                _decide(_item(), "edit", keep_links=invalid)
        _decide(_item(), "edit", definition="Owner's wording.", keep_links=[0])
        assert len(_item()["published"]["links"]) == 1
    with open_storage(tmp_path):
        assert _item()["published"]["definition"] == "Owner's wording."
        _decide(_item(), "restore")
        assert _item()["published"] == first["proposed"]
        assert not store().query_read(select(app.documentation_decisions))
        assert store().query_read(select(s.term))[0]["description"] == "Old definition"
        store().query_write(s.catalog_database.delete())
        assert not store().query_read(select(app.concept_revisions))


@pytest.mark.parametrize("change", ["access", "link", "target"])
def test_invalidate_dependent_publications(
    local: Any, source: Path, change: str
) -> None:
    _seed()
    _generate()
    pending = _item()
    _decide(_item("plan-col"), "approve")
    with pytest.raises(docs.Conflict):
        _decide(pending, "approve")
    _decide(_item(), "approve")
    before = _item()
    write = store().query_write
    if change == "access":
        write(s.tag.insert().values(id="pii", name="PII"))
        write(s.tag_target.insert().values(column_id="plan-col", tag_id="pii"))
    elif change == "link":
        write(s.column__semantic_fk.update().values(use_in_join_paths=False))
    else:
        write(
            s.catalog_column.update()
            .where(s.catalog_column.c.id == "plan-col")
            .values(description="Owner edit")
        )
    assert concepts.read("example", admin=False) == []
    assert concepts.portable(docs.catalog("example"))["concepts"] == []
    assert not any(
        row["proposed"] and row["id"] == before["id"]
        for row in concepts.read("example", admin=True)
    )
    with pytest.raises(docs.Conflict):
        _decide(before, "edit", definition="stale")
