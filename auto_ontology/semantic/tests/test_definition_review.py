# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Population review across generated terms, physical columns and glossary attributes."""

import json
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from auto_ontology.semantic import attribute_descriptions, definition_review as review
from auto_ontology.semantic import deterministic, term_extractor
from auto_ontology.semantic.models import ColumnAttributeSpec, ProcessTableResult
from auto_ontology.semantic.scope_evidence import CategoryGroup, ScopeEvidence

MIXED = ScopeEvidence(
    (CategoryGroup("Kind", ("commercial", "emergency"), (200, 1), True),)
)


def _table(*drafts, scope=MIXED):
    return review.TableReview(
        "t", "Vehicles", {"Weight": "integer"}, scope, set(), list(drafts)
    )


@pytest.fixture
def audit(monkeypatch):
    events = []
    monkeypatch.setattr(review, "write_transaction", nullcontext)
    monkeypatch.setattr(review, "_record_events", events.extend)
    return events


def _reply(monkeypatch, *pairs):
    claims = {
        "supported": "none",
        "too_narrow": "population",
        "insufficient": "meaning",
    }
    response = review.Decisions(
        decisions=[
            review.Decision(slot=i, verdict=v, claim=claims[v]) for i, v in pairs
        ]
    )
    client = Mock(return_value=response)
    monkeypatch.setattr(review, "get_llm_client", Mock())
    monkeypatch.setattr(review, "invoke_with_structured_output", client)
    return client


def test_majority_qualifier_cannot_validate_itself(monkeypatch):
    draft = review.Draft(
        "term", "term", "Vehicles", "An individual commercial vehicle."
    )
    client = _reply(monkeypatch, (0, "supported"))
    (result,) = review._assess_table(_table(draft))
    assert result.finding == review.Finding("rule", "too_narrow", "population")
    assert result.repair is None
    assert '"emergency": 1' in client.call_args.args[1][1].content
    assert "commercial" not in result.explanation()
    assert "commercial" not in draft.neutral("Vehicles")


@pytest.mark.parametrize(
    "text",
    [
        "A commercial or emergency vehicle.",
        "A vehicle in the fleet.",
        "A fleet vehicle.",
    ],
)
def test_inclusive_and_unrelated_modifiers_survive(monkeypatch, text):
    _reply(monkeypatch, (0, "supported"))
    (result,) = review._assess_table(
        _table(review.Draft("term", "id", "Vehicles", text))
    )
    assert result.finding.reason == "supported"


def test_insufficient_duplicate_missing_and_empty_drafts(monkeypatch):
    drafts = [
        review.Draft("term", str(i), "Vehicles", text)
        for i, text in enumerate(
            ["A privately insured vehicle.", "A vehicle.", "A vehicle.", ""]
        )
    ]
    _reply(
        monkeypatch,
        (0, "insufficient"),
        (1, "supported"),
        (1, "supported"),
        (3, "supported"),
        (99, "supported"),
    )
    results = review._assess_table(_table(*drafts, scope=ScopeEvidence()))
    assert [x.finding.reason for x in results] == [
        "insufficient",
        "unverified",
        "unverified",
        "empty",
    ]
    assert all(x.repair is None for x in results)
    assert all(
        x.draft.neutral("Vehicles") == "One record in the Vehicles table."
        for x in results
    )


def test_unavailable_review_is_safe_and_does_not_echo_errors(
    monkeypatch, caplog, audit
):
    monkeypatch.setattr(
        review, "get_llm_client", Mock(side_effect=ValueError("SENSITIVE"))
    )
    draft = review.Draft("attribute", "a", "Weight", "SENSITIVE")
    replace = Mock(return_value=True)
    monkeypatch.setattr(review, "replace_draft", replace)
    review.review_definitions({"t": _table(draft)}, None)
    args = replace.call_args.args
    assert args[:4] == ("t", "attribute", "a", "SENSITIVE")
    assert "Weight" in args[4] and "SENSITIVE" not in str(args[4:]) + caplog.text + str(
        audit
    )
    assert audit[0]["outcome"] == "flagged" and audit[0]["reason"] == "unverified"


def test_only_changed_index_entries_are_replaced(monkeypatch, audit):
    term = review.Draft("term", "term", "Vehicles", "A commercial vehicle.")
    column = review.Draft("column", "col", "Weight", "Weight for commercial vehicles.")
    attr = review.Draft("attribute", "a", "Weight", column.text)
    _reply(monkeypatch, (0, "too_narrow"), (1, "too_narrow"), (2, "supported"))
    replace = Mock(
        side_effect=[True, True, False]
    )  # Human edited the term during review.
    monkeypatch.setattr(review, "replace_draft", replace)
    refresh = Mock()
    monkeypatch.setattr(review, "refresh_catalog_embeddings", refresh)
    attrs = [
        dict(
            term_name="Vehicle",
            id="a",
            source_column="Weight",
            sample_values=["private"],
        ),
        dict(term_name="Vehicle", id="b", source_column="Fleet"),
    ]
    monkeypatch.setattr(
        review,
        "fetch_terms_and_attributes_for_table",
        Mock(return_value=([dict(name="Vehicle", id="term")], attrs)),
    )
    embedder = Mock()
    rows = [{"metadata": {"id": "a"}}]
    embedder.embed_term_rows.return_value = rows
    write = Mock()
    monkeypatch.setattr(review, "write_embedded_rows", write)
    review.review_definitions({"t": _table(term, column, attr)}, embedder)
    assert {e["kind"]: e["outcome"] for e in audit} == {
        "term": "skipped_stale",
        "column": "neutral_column",
        "attribute": "flagged",
    }
    refresh.assert_called_once_with(["col", "t"], sample_column_ids=set())
    embedder.embed_term_rows.assert_called_once_with({}, [attrs[0]])
    assert attrs[0]["sample_values"] is None
    embedder.vdb.delete_by_id.assert_called_once_with("a")
    write.assert_called_once_with(embedder.vdb, rows)


def test_resolved_context_excludes_stale_edits_and_unavailable_pii(monkeypatch):
    monkeypatch.setattr(review, "_resolve_connector", Mock(return_value=None))
    monkeypatch.setattr(review, "is_flag_enabled", Mock(return_value=True))
    monkeypatch.setattr(review, "pii_column_names", Mock(side_effect=RuntimeError()))
    monkeypatch.setattr(
        review,
        "fetch_table_context",
        Mock(
            return_value={
                "columns": [
                    dict(
                        id="col",
                        name="Weight",
                        data_type="integer",
                        own_description="edited",
                        sample_values=["secret"],
                    )
                ]
            }
        ),
    )
    collect = Mock(return_value=ScopeEvidence())
    monkeypatch.setattr(review, "collect_scope_evidence", collect)
    result = ProcessTableResult(
        generated_columns={"col": "draft"}, generated_terms={"term": "A vehicle."}
    )
    item = review.prepare_reviews("db", [({"id": "t", "name": "Vehicles"}, result)])[
        "t"
    ]
    assert collect.call_args.kwargs["resolved"] is True
    assert collect.call_args.kwargs["capture_sample_values"] is False
    assert item.sample_columns is None
    assert [d.item_id for d in item.drafts] == ["term"]
    assert "secret" not in repr(item)


def test_attribute_retry_uses_evidence_without_revisiting_old_term(monkeypatch):
    row = dict(
        table_id="t",
        table_name="Vehicles",
        term_name="Vehicle",
        column_id="c",
        column_name="Weight",
        attribute_id="a",
        data_type="integer",
        sample_values='["secret"]',
    )
    stage = attribute_descriptions
    monkeypatch.setattr(stage, "fetch_attributes_to_describe", Mock(return_value=[row]))
    monkeypatch.setattr(stage, "fetch_semantic_fk_ends", Mock(return_value=[]))
    monkeypatch.setattr(stage, "prepare_reviews", Mock(return_value={"t": _table()}))
    monkeypatch.setattr(stage, "store_attribute_descriptions", Mock(return_value=1))
    describe = Mock(return_value={"Weight": "The weight of the vehicle."})
    monkeypatch.setattr(stage, "describe_columns", describe)
    reviews = {}
    assert stage.describe_column_attributes("shop", reviews=reviews) == 1
    prompt = describe.call_args.args[1]
    assert "emergency" in prompt and "secret" not in prompt
    assert [d.item_id for d in reviews["t"].drafts] == ["a"]


def test_scope_is_context_only_in_both_first_pass_prompts(monkeypatch):
    describe = Mock(return_value={})
    monkeypatch.setattr(deterministic, "describe_columns", describe)
    deterministic._describe_column_batch(
        [dict(name="Weight", data_type="integer")], {}, scope_prompt=MIXED.prompt
    )
    assert "emergency" in describe.call_args.args[1]
    assert set(describe.call_args.args[2]) == {"Weight"}
    spec = ColumnAttributeSpec(
        source_column="Weight",
        name="Weight",
        datatype="integer",
        column_description="Weight of goods.",
        generated_description=True,
    )
    call = Mock(return_value=None)
    monkeypatch.setattr(term_extractor, "get_llm_client", Mock())
    monkeypatch.setattr(term_extractor, "invoke_with_structured_output", call)
    term_extractor.extract_term(
        {"name": "Vehicles"}, {"scope_prompt": MIXED.prompt}, [spec]
    )
    prompt = call.call_args.args[1][1].content
    assert "emergency" in prompt and "generated draft: Weight of goods." in prompt
    assert "source_column=Kind" not in prompt


def test_unavailable_embeddings_do_not_stop_remaining_reviews(monkeypatch, audit):
    _reply(monkeypatch, (0, "insufficient"))
    first = _table(review.Draft("column", "c", "Weight", "An unsupported rule."))
    second = _table(review.Draft("term", "t2", "Vehicles", "An unsupported claim."))
    second.table_id = "other"
    write = Mock(return_value=True)
    monkeypatch.setattr(review, "replace_draft", write)
    monkeypatch.setattr(
        review, "refresh_catalog_embeddings", Mock(side_effect=RuntimeError())
    )
    review.review_definitions({"t": first, "other": second}, None)
    assert [call.args[0] for call in write.call_args_list] == ["t", "other"]


@pytest.mark.parametrize(
    "claim",
    [
        "All observed values are 7.",
        "Observed uniformly at 4.5.",
        "Observed values of one unit.",
    ],
)
def test_identical_samples_do_not_establish_a_constant(monkeypatch, claim):
    _reply(monkeypatch, (0, "supported"))
    draft = review.Draft("attribute", "key", "Weight", claim)
    (result,) = review._assess_table(_table(draft, scope=ScopeEvidence()))
    assert result.finding == review.Finding("rule", "sample_claim", "distribution")
    assert result.repair is None


def _decision(verdict="supported", claim="none"):
    return review.Decisions(
        decisions=[review.Decision(slot=0, verdict=verdict, claim=claim)]
    )


def test_recheck_uses_same_source_but_no_original_draft(monkeypatch, audit):
    draft = review.Draft("attribute", "a", "Weight", "Weight in unauthorized units.")
    table = _table(draft)
    table.facts = review.DefinitionFacts(
        {"name": "Vehicles"}, {"Weight": {"schema": {"unit": "kg"}}}
    )
    new = "Weight of the vehicle in kilograms."
    client = _reply(monkeypatch)
    client.side_effect = [
        _decision("insufficient", "unit"),
        review.Rewrite(text=new),
        _decision(),
    ]
    write = Mock(return_value=True)
    monkeypatch.setattr(review, "replace_draft", write)
    review.review_definitions({"t": table}, None)
    prompts = [call.args[1][1].content for call in client.call_args_list]
    assert len(prompts) == 3 and all('"kg"' in p for p in prompts)
    assert new in prompts[-1] and "unauthorized" not in prompts[-1]
    assert "Unsupported claim category" not in prompts[-1]
    assert write.call_args.args == ("t", "attribute", "a", draft.text, new, None)
    assert "unit" in write.call_args.kwargs["repair_reason"]
    assert audit == [
        dict(
            table_id="t",
            item_id="a",
            kind="attribute",
            stage="judge",
            reason="insufficient",
            claim="unit",
            outcome="repaired",
            recheck="supported",
        )
    ]
    assert not any(text in str(audit) for text in [draft.text, new, "kg"])


@pytest.mark.parametrize(
    ("candidate", "recheck", "expected"),
    [
        (
            "Weight for tax purposes.",
            _decision("insufficient", "purpose"),
            "insufficient",
        ),
        ("All observed values are 7.", _decision(), "sample_claim"),
        ("Weight of the vehicle.", None, "unverified"),
        ("Weight of the vehicle.", _decision("supported", "purpose"), "unverified"),
        ("Weight in pounds.", None, "no_revision"),
        ("", None, "no_revision"),
        ("The Weight value recorded for a row in Vehicles.", None, "no_revision"),
    ],
)
def test_failed_recheck_is_neutral_and_flagged(
    monkeypatch, audit, candidate, recheck, expected
):
    draft = review.Draft("attribute", "a", "Weight", "Weight in pounds.")
    client = _reply(monkeypatch)
    client.side_effect = [
        _decision("insufficient", "unit"),
        review.Rewrite(text=candidate),
        recheck,
    ]
    write = Mock(return_value=True)
    monkeypatch.setattr(review, "replace_draft", write)
    review.review_definitions({"t": _table(draft)}, None)
    assert client.call_count == (2 if expected == "no_revision" else 3)
    assert write.call_args.args[4] == draft.neutral("Vehicles")
    assert write.call_args.args[5] and write.call_args.kwargs["repair_reason"] is None
    assert audit[0]["outcome"] == "flagged" and audit[0]["recheck"] == expected


def test_disputed_facts_prevent_auto_approval(monkeypatch):
    draft = review.Draft("column", "c", "Weight", "Weight of one vehicle in pounds.")
    table = _table(draft)
    table.facts = review.DefinitionFacts(
        {"name": "Vehicles"}, {"Weight": {"disputed": ["unit"]}}
    )
    client = _reply(monkeypatch, (0, "supported"))
    (result,) = review._assess_table(table)
    assert client.call_count == 1 and result.repair is None
    assert result.finding.stage == "source" and result.finding.reason == "conflict"


def test_batch_boundaries_and_order_do_not_change_field_bindings(monkeypatch):
    drafts = [
        review.Draft("attribute", str(i), f"Measure{i}", f"Reading {i}.")
        for i in range(51)
    ]

    def reply(client, messages, schema):
        data = json.loads(messages[1].content.splitlines()[0])
        # Responses may themselves arrive in a different order.
        decisions = []
        for d in reversed(data["drafts"]):
            known = int(d["field"].removeprefix("Measure")) % 3 != 0
            decisions.append(
                review.Decision(
                    slot=d["slot"],
                    verdict="supported" if known else "insufficient",
                    claim="none" if known else "meaning",
                )
            )
        return review.Decisions(decisions=decisions)

    client = _reply(monkeypatch)
    client.side_effect = reply
    for size in (1, 5, 24, 51):
        monkeypatch.setattr(review, "_BATCH", size)
        for order in (drafts, drafts[::-1], drafts[30:] + drafts[:30]):
            results = review._assess_table(_table(*order))
            assert len(results) == len(drafts)
            assert {
                x.draft.item_id for x in results if x.finding.reason == "insufficient"
            } == {str(i) for i in range(0, 51, 3)}


def test_truncated_batch_retries_once_with_local_slot_numbers(monkeypatch):
    drafts = [
        review.Draft("attribute", str(i), f"F{i}", f"Label {i}") for i in range(5)
    ]
    client = _reply(monkeypatch)

    def reply(_, messages, schema):
        batch = json.loads(messages[1].content.splitlines()[0])["drafts"]
        if len(batch) > 3 or batch[0]["field"] == "F0":
            return None
        return review.Decisions(
            decisions=[
                review.Decision(slot=d["slot"], verdict="supported", claim="none")
                for d in batch
            ]
        )

    client.side_effect = reply
    results = review._assess_table(_table(*drafts))
    assert client.call_count == 3
    assert [r.finding.reason for r in results] == ["unverified"] * 2 + ["supported"] * 3


def test_repair_and_audit_commit_together(monkeypatch, tmp_path):
    from auto_ontology.dal import local_migrations, schema as s
    from auto_ontology.dal.session import local_store, store

    with local_store(tmp_path / "events.sqlite3") as engine:
        local_migrations.upgrade(engine)
        table = s.catalog_column
        store().query_write(s.catalog_database.insert().values(id="db", name="db"))
        store().query_write(
            s.catalog_schema.insert().values(id="s", name="plant", database_id="db")
        )
        store().query_write(
            s.catalog_table.insert().values(id="t", schema_id="s", name="Vehicles")
        )
        store().query_write(
            table.insert().values(
                id="c", table_id="t", name="Weight", description="SENSITIVE"
            )
        )
        draft = review.Draft("column", "c", "Weight", "SENSITIVE")
        result = review.Assessment(
            draft,
            review.Finding("judge", "insufficient", "unit"),
            "Weight of the vehicle.",
            "supported",
        )
        item = _table(draft)
        item.sample_columns = None
        record = review._record_events
        with monkeypatch.context() as patch:

            def fail_after_insert(events):
                record(events)
                raise RuntimeError("simulated audit failure")

            patch.setattr(review, "_record_events", fail_after_insert)
            with pytest.raises(RuntimeError, match="audit failure"):
                review._apply(item, [result], None)
        assert not store().query_read("SELECT * FROM definition_review_event")
        assert (
            store().query_read("SELECT description FROM catalog_column")[0][
                "description"
            ]
            == "SENSITIVE"
        )
        review._apply(item, [result], None)
        (event,) = store().query_read("SELECT * FROM definition_review_event")
        assert event["outcome"] == "repaired" and "SENSITIVE" not in str(event)
        assert (
            store().query_read("SELECT repair_reason FROM catalog_column")[0][
                "repair_reason"
            ]
            == result.explanation()
        )


def test_link_supports_association_without_assigning_an_actor(monkeypatch, audit):
    draft = review.Draft(
        "attribute", "a", "TeamId", "Team that authorized the transfer.", "team_id"
    )
    table = review.TableReview(
        "t",
        "Transfers",
        {"TeamId": "integer"},
        ScopeEvidence(),
        set(),
        [draft],
        review.DefinitionFacts(
            {"name": "Transfers"},
            {"TeamId": {"type": "integer"}},
            ("TeamId → Teams.Id",),
        ),
    )
    client = _reply(monkeypatch)
    revised = "Team associated with the transfer."
    client.side_effect = [
        _decision("insufficient", "relationship"),
        review.Rewrite(text=revised),
        _decision(),
    ]
    write = Mock(return_value=True)
    monkeypatch.setattr(review, "replace_draft", write)
    review.review_definitions({"t": table}, None)
    for call in client.call_args_list:
        assert "TeamId → Teams.Id" in call.args[1][1].content
    assert write.call_args.kwargs["column_id"] == "team_id"
    assert write.call_args.args[4] == revised
    assert audit[0]["claim"] == "relationship" and audit[0]["outcome"] == "repaired"


@pytest.mark.parametrize(
    "text",
    [
        "Department code, up to 12 characters.",
        "Department code limited to 12 characters.",
        "A code with a maximum length of 12 characters.",
    ],
)
def test_declared_width_alone_is_not_an_enforced_limit(monkeypatch, text):
    from types import SimpleNamespace

    draft = review.Draft("attribute", "a", "DepartmentCode", text)
    table = _table(draft)
    table.columns = {"DepartmentCode": "NVARCHAR(12)"}
    client = _reply(monkeypatch, (0, "supported"))
    assert review._assess_table(table)[0].finding.reason == "supported"
    table.facts = review.load_definition_facts(
        "t", {}, SimpleNamespace(dialect="sqlite"), pii_columns=None
    )
    client.side_effect = [
        _decision(),
        review.Rewrite(text="Code of the department."),
        _decision(),
    ]
    (result,) = review._assess_table(table)
    assert result.finding == review.Finding("rule", "unenforced_length", "constraint")
    assert result.repair == "Code of the department."
    assert "SQLite type parameters" in client.call_args.args[1][1].content
    assert not review._unproven_length(
        table,
        review.Draft("column", "c", "DepartmentCode", "Code declared as NVARCHAR(12)."),
    )
    table.facts.fields["DepartmentCode"] = {
        "approved_document": {"description": "Code limited to 12 characters."}
    }
    assert not review._unproven_length(table, draft)


@pytest.mark.parametrize(
    ("text", "conflict"),
    [
        (
            "A vehicle, whether or not it is associated with an owner, color or fuel type.",
            True,
        ),
        ("A vehicle with or without a fuel type.", True),
        (
            "A vehicle optionally linked to an owner, while a fuel type is required.",
            False,
        ),
        ("A vehicle with or without a registered owner.", False),
        ("A vehicle recorded with its fuel type.", False),
    ],
)
def test_optional_relationship_lists_respect_required_targets(
    monkeypatch, text, conflict
):
    draft = review.Draft("term", "t", "Vehicles", text)
    table = _table(draft)
    table.facts = review.DefinitionFacts(
        {"name": "Vehicles"}, required_references=("FuelType",)
    )
    client = _reply(monkeypatch, (0, "supported"))
    if conflict:
        client.side_effect = [
            _decision(),
            review.Rewrite(text="One vehicle in the fleet."),
            _decision(),
        ]
    (result,) = review._assess_table(table)
    assert (result.finding.reason == "required_reference") == conflict
    assert (result.repair is not None) == conflict
    assert (
        '"required_outgoing_references": ["FuelType"]'
        in client.call_args.args[1][1].content
    )
