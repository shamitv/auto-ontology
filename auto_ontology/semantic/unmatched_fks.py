# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Give suspected FK columns that found no target a ColumnAttribute.

``process_table`` keeps every suspected FK column — declared, or suggested by
the LLM — out of its table's Term, expecting semantic FK resolution to link it
to the attribute it references instead. A column resolution could not link (a
key that is also a foreign key, a reference to a table that
was never ingested, an inferred match the values or the join refuted) would
otherwise belong to nothing. After resolution it is attached like any other
column: to its table's Term, or to a new Term when the table has none — a
junction table, whose columns were all keys, is the usual case.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from auto_ontology.dal.attributes import (
    find_unlinked_fk_columns,
    merge_column_attribute,
)
from auto_ontology.dal.datasources import fetch_table_by_id, fetch_table_context
from auto_ontology.dal.terms import fetch_terms_and_attributes_for_table
from auto_ontology.ingestion_service.profile_summary import read_profile_summary
from auto_ontology.infra.feature_flags import is_flag_enabled
from auto_ontology.semantic.cancellation import is_cancelled
from auto_ontology.semantic.definition_review import Draft, TableReview, prepare_reviews
from auto_ontology.semantic.deterministic import (
    column_attribute_specs,
    fill_missing_column_descriptions,
)
from auto_ontology.semantic.domain import DomainSummary
from auto_ontology.semantic.embed import SemanticEmbedder
from auto_ontology.semantic.models import ColumnAttributeSpec, ProcessTableResult
from auto_ontology.semantic.term_extractor import (
    apply_display_names_to_specs,
    extract_term,
)
from auto_ontology.semantic.visit_enter import (
    commit_terms,
    pii_column_names,
    term_commit_lock,
    terms_with_assignments,
)
from auto_ontology.utils.sample_values import parse_sample_values
from auto_ontology.vdb.records import write_embedded_rows

logger = logging.getLogger(__name__)


def attach_unmatched_fk_columns(
    database_name: str,
    embedder: SemanticEmbedder | None = None,
    *,
    domain_summary: DomainSummary | None = None,
    excluded_table_ids: frozenset[str] = frozenset(),
    reviews: dict[str, TableReview] | None = None,
    deferred_column_ids: frozenset[str] = frozenset(),
) -> int:
    """Attach unlinked suspected FK columns that do not need more verification.

    The term step assigns every column it is given, so once all tables went
    through ``process_table`` a column with no ColumnAttribute is a suspected
    FK that resolution did not link. An attached column is never resolved again,
    so *deferred_column_ids* names those resolution could not decide in this
    run: they stay unlinked for the next pass. A table left with nothing but
    such columns still gets its Term, so that it can be found meanwhile. Returns
    the number of ColumnAttributes written.
    """
    by_table: dict[str, set[str]] = defaultdict(set)
    waiting: dict[str, set[str]] = defaultdict(set)
    for row in find_unlinked_fk_columns(
        database_name, excluded_table_ids=excluded_table_ids
    ):
        columns = waiting if row["id"] in deferred_column_ids else by_table
        columns[row["table_id"]].add(row["name"])
    if not by_table and not waiting:
        logger.info("attach_unmatched_fk_columns: no unmatched FK columns to attach")
        return 0

    generate_descriptions = is_flag_enabled("description_generation_enabled")
    if not generate_descriptions:
        logger.info(
            "attach_unmatched_fk_columns: description_generation_enabled is off — "
            "undocumented columns stay without a description"
        )

    written = 0
    for table_id, column_names in sorted(by_table.items()):
        if is_cancelled():
            logger.info("attach_unmatched_fk_columns: cancelled")
            break
        try:
            written += _attach_table(
                table_id,
                column_names,
                embedder,
                domain_summary=domain_summary,
                generate_descriptions=generate_descriptions,
                reviews=reviews,
                database_name=database_name,
            )
        except Exception:
            logger.exception(
                "attach_unmatched_fk_columns: failed for table %s", table_id
            )
    for table_id in sorted(waiting.keys() - by_table.keys()):
        if is_cancelled():
            logger.info("attach_unmatched_fk_columns: cancelled")
            break
        try:
            _create_missing_term(
                table_id,
                waiting[table_id],
                embedder,
                domain_summary,
                reviews=reviews,
                database_name=database_name,
            )
        except Exception:
            logger.exception(
                "attach_unmatched_fk_columns: no Term created for table %s", table_id
            )
    return written


def _review_context(
    table: dict[str, Any],
    database_name: str,
    reviews: dict[str, TableReview] | None,
) -> tuple[dict[str, Any], TableReview | None] | None:
    table_id = table["id"]
    ctx = fetch_table_context(table_id)
    # Tables made entirely of suspected keys may have had no first-pass
    # definition. Give late drafts the same source context and review.
    review = None
    if reviews is not None:
        if table_id not in reviews:
            reviews.update(
                prepare_reviews(database_name, [(table, ProcessTableResult())])
            )
        review = reviews.get(table_id)
        if review is None:
            return None
        ctx = {
            **ctx,
            "definition_facts": review.facts,
            "scope_prompt": review.scope.prompt,
        }
    return ctx, review


def _create_missing_term(
    table_id: str,
    column_names: set[str],
    embedder: SemanticEmbedder | None,
    domain_summary: DomainSummary | None,
    *,
    reviews: dict[str, TableReview] | None,
    database_name: str,
) -> None:
    """Give a table without a Term one, leaving *column_names* unattached.

    The next pass links them or attaches them to this Term.
    """
    table = fetch_table_by_id(table_id)
    if table is None:
        return
    with term_commit_lock:
        if fetch_terms_and_attributes_for_table(table_id)[0]:
            return
        context = _review_context(table, database_name, reviews)
        if context is None:
            return
        ctx, review = context
        columns = [col for col in ctx["columns"] if col.get("name") in column_names]
        specs = column_attribute_specs(columns, [])
        if not specs:
            return
        term_result = extract_term(table, ctx, specs, domain_summary=domain_summary)
        term_names: list[str] = []
        generated = commit_terms(
            [(term, []) for term in term_result.terms[:1]],
            {},
            table_id,
            term_names,
            [],
            fallback_reason=term_result.fallback_reason,
        )
        if review:
            review.drafts.extend(
                Draft("term", key, table["name"], text)
                for key, text in generated.items()
            )
        logger.info(
            "[%s] had no Term; created %s, FK column(s) %s wait for the next compile",
            table["name"],
            term_names,
            sorted(column_names),
        )
        if term_names and embedder is not None:
            _embed_table_terms(table, embedder, review)


def _attach_table(
    table_id: str,
    column_names: set[str],
    embedder: SemanticEmbedder | None,
    *,
    domain_summary: DomainSummary | None,
    generate_descriptions: bool,
    reviews: dict[str, TableReview] | None,
    database_name: str,
) -> int:
    table = fetch_table_by_id(table_id)
    if table is None:
        return 0
    context = _review_context(table, database_name, reviews)
    if context is None:
        return 0
    ctx, review = context
    columns = [col for col in ctx["columns"] if col.get("name") in column_names]
    if generate_descriptions:
        # This pass runs after FK resolution. A tag may have changed since the
        # per-table sample, including on an already compiled table.
        try:
            withheld = pii_column_names(columns)
        except Exception:
            withheld = column_names
        profiling = {
            col["name"]: {
                "sample_values": parse_sample_values(col.get("sample_values"))
            }
            for col in columns
            if col["name"] not in withheld
            and (review is None or col["name"] in (review.sample_columns or ()))
        }
        summary = read_profile_summary(table_id) if column_names - withheld else None
        generated = fill_missing_column_descriptions(
            table_id,
            columns,
            profiling,
            table=table,
            all_columns=ctx["columns"],
            summary=summary,
            facts=review.facts if review else None,
            scope_prompt=review.scope.prompt if review else "",
        )
        if review:
            review.drafts.extend(
                Draft("column", col["id"], col["name"], col["own_description"])
                for col in columns
                if col["name"] in generated
            )
    specs = column_attribute_specs(columns, [])
    if not specs:
        return 0

    with term_commit_lock:
        terms, _ = fetch_terms_and_attributes_for_table(table_id)
        if terms:
            written = _attach_to_term(table, terms, specs)
        else:
            written = _attach_to_new_term(table, ctx, specs, domain_summary, review)
        if written and embedder is not None:
            _embed_table_terms(table, embedder, review)
    return written


def _attach_to_term(
    table: dict[str, Any],
    terms: list[dict[str, Any]],
    specs: list[ColumnAttributeSpec],
) -> int:
    term = min(terms, key=lambda t: t["name"])
    if len(terms) > 1:
        logger.warning(
            "[%s] has %d Terms; attaching unmatched FK columns to %r",
            table["name"],
            len(terms),
            term["name"],
        )
    written = 0
    for spec in specs:
        if merge_column_attribute(
            term_name=term["name"],
            table_id=table["id"],
            source_column=spec.source_column,
            attr_name=spec.display_name or spec.name,
            datatype=spec.datatype,
        ):
            written += 1
    logger.info(
        "[%s] unmatched FK column(s) %s attached to Term %r",
        table["name"],
        sorted(spec.source_column for spec in specs),
        term["name"],
    )
    return written


def _attach_to_new_term(
    table: dict[str, Any],
    ctx: dict[str, Any],
    specs: list[ColumnAttributeSpec],
    domain_summary: DomainSummary | None,
    review: TableReview | None,
) -> int:
    term_result = extract_term(table, ctx, specs, domain_summary=domain_summary)
    apply_display_names_to_specs(term_result, specs)
    fallback_reason = term_result.fallback_reason
    spec_by_column = {spec.source_column: spec for spec in specs}
    term_names: list[str] = []
    attr_names: list[str] = []
    generated = commit_terms(
        terms_with_assignments(term_result, spec_by_column),
        spec_by_column,
        table["id"],
        term_names,
        attr_names,
        fallback_reason=fallback_reason,
    )
    if review:
        review.drafts.extend(
            Draft("term", key, table["name"], text) for key, text in generated.items()
        )
    logger.info(
        "[%s] had no Term; unmatched FK column(s) %s → Terms %s%s%s",
        table["name"],
        sorted(spec_by_column),
        term_names,
        (f" — placeholder: {fallback_reason}" if fallback_reason else ""),
        (
            f" — unlabelled: {', '.join(term_result.unlabelled_columns)}"
            if term_result.unlabelled_columns
            else ""
        ),
    )
    return len(attr_names)


def _embed_table_terms(
    table: dict[str, Any], embedder: SemanticEmbedder, review: TableReview | None = None
) -> None:
    try:
        terms, attrs = fetch_terms_and_attributes_for_table(table["id"])
        attrs_by_term: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for attr in attrs:
            if review and attr.get("source_column") not in (
                review.sample_columns or ()
            ):
                attr["sample_values"] = None
            if attr.get("term_name"):
                attrs_by_term[attr["term_name"]].append(attr)
        rows = [
            row
            for term in terms
            for row in embedder.embed_term_rows(
                term, attrs_by_term.get(term["name"], [])
            )
        ]
        # The VDB appends and has no transaction, so replacements are embedded
        # first and only a node that has one loses its old row.
        replaced = {row["metadata"]["id"] for row in rows if row["metadata"].get("id")}
        missing = sorted(
            node["id"] for node in (*terms, *attrs) if node["id"] not in replaced
        )
        if missing:
            logger.warning(
                "[%s] no new embedding for %s; keeping their old vectors",
                table["name"],
                missing,
            )
        for node in (*terms, *attrs):
            if node["id"] in replaced:
                embedder.vdb.delete_by_id(node["id"])
        if rows:
            write_embedded_rows(embedder.vdb, rows)
    except Exception:
        logger.warning("[%s] re-embedding after attaching failed", table["name"])
