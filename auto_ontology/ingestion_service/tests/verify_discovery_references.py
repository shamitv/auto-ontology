# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Opt-in SQLTerrain checks. Only catalog bindings are sent to discovery."""

import pytest

from auto_ontology.ingestion_service.discovery.checks import Key, Overlap, Relationship
from .test_discovery import Fixture
from .verify_profiling_references import _reference


def test_identity_join_and_feeds(monkeypatch: pytest.MonkeyPatch) -> None:
    with _reference("PROFILE_TEST_SQLTERRAIN_DSN", monkeypatch) as db:
        account = "customer_account"
        web = "web_order_line"
        ship = "outbound_shipment_line"
        a, b = "regional_pos_feed_file_line", "regional_pos_stream_line"
        f = Fixture(db, schema="warehouse", only=[account, web, ship, a, b])
        event = "source_id store_id till_no trading_date receipt_no line_no"
        payload = "local_item_code quantity line_amount discount_amount"
        k = Key(
            table=f.tables[account],
            columns=f.cols(account, "customer_no"),
            qualifiers=f.cols(account, "source_id"),
            role="local_account",
        )
        identity, web_join, feed = f.discover(
            k,
            Relationship(
                left=f.side(ship, "web_order_id order_line_no"),
                right=f.side(web, "web_order_id line_no", "net_merchandise_amount"),
            ),
            Overlap(
                left=f.side(a, event),
                right=f.side(b, event),
                left_payload=f.cols(a, payload),
                right_payload=f.cols(b, payload),
            ),
        )
        assert identity["candidates"][0]["collisions"] > 0
        assert identity["minimal"] == [k.columns + k.qualifiers]
        assert web_join["left"]["coverage"] == 1 and web_join["right"]["multiple"] > 0
        assert float(web_join["right"]["amounts"]["repeated"]) > 0
        assert feed["agreeing_keys"] > 0 and feed["conflicts"] == 0
