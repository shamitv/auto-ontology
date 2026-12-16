# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the hand-authored fixture through real catalog and semantic writes."""

from auto_ontology.dal import session, term_families, terms


def test_semantic_catalog(semantic_catalog: dict[str, str]) -> None:
    assert terms.count_terms() == len(semantic_catalog)
    assert term_families.fetch_family_candidates("pagila")
    assert term_families.fetch_family_edges("pagila")
    assert not session.store().query_read("PRAGMA foreign_key_check")
