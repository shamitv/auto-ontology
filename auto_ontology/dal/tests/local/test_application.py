# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Local application records share one transaction and survive restarts."""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine
from sqlalchemy import select

from auto_ontology.dal import application as app, connections, session
from auto_ontology.infra import feature_flags
from auto_ontology.ingestion_service import history
from auto_ontology.server.chat import conversation_dal as chat, settings_dal
from auto_ontology.server.users import postgres_dal
from py_ontology._storage import open_storage


def test_application_records(tmp_path: Path) -> None:
    cid = uuid4()
    with open_storage(tmp_path):
        write = session.store().query_write
        for uid in ("owner", "other"):
            write(
                app.users.insert().values(
                    id=uid,
                    name=uid,
                    email=uid + "@example.org",
                    role="admin" if uid == "owner" else "viewer",
                )
            )
        write(
            app.configurations.insert().values(
                key="sql_query_timeout_seconds", value="71"
            )
        )
        write(app.acronyms.insert().values(name="km", description="kilometre"))
        write(app.prompts.insert().values(content="Use metric units"))
        first = chat.prepare_conversation(
            conversation_id=cid, user_id="owner", question="Length?", source="app"
        )
        chat.persist_assistant_result(
            conversation_id=cid,
            user_id="owner",
            analytics_id=first.analytics_id,
            response="2 km",
            sql_code="SELECT 2",
        )
        chat.persist_result_message(
            conversation_id=cid, user_id="owner", content="chart", sql_response="[]"
        )
        with pytest.raises(chat.ConversationAccessError):
            chat.prepare_conversation(
                conversation_id=cid, user_id="other", question="private?", source="app"
            )
        history.record_run_finish(history.record_run_start(), history.RUN_FAILED)
        assert history.get_last_failure_if_most_recent()
        history.record_run_finish(history.record_run_start(), history.RUN_SUCCEEDED)
    with open_storage(tmp_path):
        assert postgres_dal.is_admin("owner") and not postgres_dal.is_admin("other")
        assert settings_dal.fetch_custom_prompts() == "Use metric units"
        assert settings_dal.fetch_acronyms() == [
            {"name": "km", "description": "kilometre"}
        ]
        assert feature_flags.get_sql_query_timeout_seconds() == 71
        assert (
            history.get_last_successful_run()
            and not history.get_last_failure_if_most_recent()
        )
        assert session.store().query_read(select(app.analytics.c.response)) == [
            {"response": "2 km"}
        ]
        second = chat.prepare_conversation(
            conversation_id=cid, user_id="owner", question="What else?", source="app"
        )
        assert second.history == [chat.ConversationTurn("Length?", "2 km", "SELECT 2")]
        session.store().query_write(app.users.delete())
        for table in (app.analytics, app.conversations, app.messages):
            assert not session.store().query_read(select(table))


def test_local_connections_do_not_fall_back_to_plaintext_or_vault(
    local: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        connections, "read_secret", lambda *_: pytest.fail("Vault contacted")
    )
    connections.insert_connection(
        connection='{"host":"server","type":"postgres"}', database_name="source"
    )
    for payload in (
        '{"password":"private"}',
        '{"host":"postgresql://me:private@host/db"}',
        '{"options":{"access_token":"private"}}',
        '{"private_key":"private"}',
    ):
        with pytest.raises(ValueError, match="metadata") as caught:
            connections.insert_connection(connection=payload, database_name="source")
        assert "private" not in str(caught.value)
    assert connections.list_connections() == [{"host": "server", "type": "postgres"}]
    connections.clear_connection(database_name="source")
    assert not connections.list_connections()
