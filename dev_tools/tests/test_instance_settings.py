# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Configuration isolation and filesystem ownership for local instances."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from py_ontology import config
from py_ontology._instance import instance_lock
from py_ontology.config import ModelEndpoint, load_settings


def test_defaults_and_no_implicit_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("PY_ONTOLOGY_PORT=9123\nREASONING_MODEL=unsolicited")
    key = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
    settings = load_settings(environ={key: str(tmp_path)})
    assert settings.data_dir == tmp_path / "py-ontology"
    assert (settings.host, settings.port, settings.log_level) == (
        "127.0.0.1",
        3010,
        "INFO",
    )
    assert settings.reasoning is settings.embedding is None
    assert not settings.sources and not settings.rerank_enabled


def test_windows_uses_local_app_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "sys", SimpleNamespace(platform="win32"))
    env = {"LOCALAPPDATA": str(tmp_path)}
    assert load_settings(environ=env).data_dir == tmp_path / "py-ontology"
    assert (
        load_settings(environ={}).data_dir == Path.home() / "AppData/Local/py-ontology"
    )
    env["PY_ONTOLOGY_DATA_DIR"] = str(tmp_path / "chosen")
    assert load_settings(environ=env).data_dir == tmp_path / "chosen"


def test_precedence_and_secret_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "settings.toml"
    file.write_text("""
    data_dir = "relative"
    port = 4010
    log_level = "warning"
    sources = ["sqlite:////sample.sqlite"]
    [reasoning]
    endpoint = "https://example.invalid/v1"
    api_key = "file-secret"
    model = "remote"
    """)
    monkeypatch.chdir(tmp_path.parent)
    assert load_settings(config=file, environ={}).data_dir == tmp_path / "relative"
    env = {
        "PY_ONTOLOGY_PORT": "4011",
        "REASONING_ENDPOINT": "http://localhost:8080/v1",
        "REASONING_MODEL": "local",
        "EMBED_ENDPOINT": "http://localhost:8081/v1",
        "EMBED_MODEL": "embed",
        "EMBED_API_KEY": "embed-secret",
        "CONNECTION_STRINGS": "sqlite:////other.sqlite,\npostgres://user:source-secret@localhost/shop",
        "AUTO_ONTOLOGY_ADMIN_PASSWORD": "admin-secret",
    }
    settings = load_settings(config=file, environ=env, data_dir="explicit")
    assert settings.data_dir == tmp_path.parent / "explicit"
    assert (settings.port, settings.log_level) == (4011, "WARNING")
    assert settings.reasoning == ModelEndpoint("http://localhost:8080/v1", "local")
    assert settings.non_reasoning == settings.reasoning
    assert settings.embedding.api_key == "embed-secret"
    assert len(settings.sources) == 2
    assert "secret" not in repr(settings)
    assert "secret" not in repr(settings.embedding)
    override = ModelEndpoint("http://localhost:8000/v1", "manual")
    explicit = load_settings(
        config=file, environ=env, reasoning=override, sources=[], port=0
    )
    assert explicit.reasoning == override
    assert explicit.sources == ()
    assert explicit.port == 0


def test_shared_credentials_stay_with_their_provider() -> None:
    settings = load_settings(
        environ={
            "DEFAULT_MODELS_ENDPOINT": "https://example.invalid/v1",
            "DEFAULT_MODELS_MODEL": "chat",
            "DEFAULT_MODELS_API_KEY": "secret",
            "EMBED_ENDPOINT": "http://localhost:8081/v1",
            "EMBED_MODEL": "embedding",
        }
    )
    assert settings.reasoning.api_key == "secret"
    assert settings.embedding.api_key is None


def test_cli_model_ids_override_only_the_selected_roles(tmp_path: Path) -> None:
    config = tmp_path / "settings.toml"
    config.write_text("""
    [reasoning]
    endpoint = "https://api.deepseek.com"
    model = "old-chat"
    api_key = "chat-secret"
    thinking = "disabled"
    [embedding]
    endpoint = "https://file.invalid"
    model = "old-embed"
    api_key = "file-secret"
    [reviewer]
    endpoint = "https://review.invalid"
    model = "review"
    """)
    env = {"EMBED_ENDPOINT": "https://env.invalid", "EMBED_API_KEY": "env-secret"}
    settings = load_settings(
        config=config,
        environ=env,
        _cli_models={"reasoning": {"model": "chat"}, "embedding": {"model": "vec"}},
    )
    assert settings.reasoning == ModelEndpoint(
        "https://api.deepseek.com", "chat", "chat-secret", "disabled"
    )
    assert settings.non_reasoning == settings.reasoning
    assert settings.embedding == ModelEndpoint(
        "https://env.invalid", "vec", "env-secret"
    )
    assert settings.reviewer == ModelEndpoint("https://review.invalid", "review")
    assert settings.managed == ("embedding", "reasoning", "reviewer")
    assert "secret" not in repr(settings)
    # The next launch still sees the file. A lone environment key can't fill it in.
    assert load_settings(config=config, environ={}).reasoning.model == "old-chat"
    with pytest.raises(ValueError, match="Invalid reasoning"):
        load_settings(config=config, environ={"REASONING_API_KEY": "new-secret"})


def test_cli_provider_switch_drops_keys_and_thinking(tmp_path: Path) -> None:
    config = tmp_path / "settings.toml"
    config.write_text("""
    [embedding]
    endpoint = "https://embedding.invalid/v1"
    model = "old-embed"
    api_key = "file-secret"
    """)
    env = {
        "DEFAULT_MODELS_ENDPOINT": "https://api.deepseek.com",
        "DEFAULT_MODELS_MODEL": "chat",
        "DEFAULT_MODELS_API_KEY": "shared-secret",
        "REASONING_THINKING": "enabled",
    }
    target = "https://other.invalid/v1"
    new = {"endpoint": target, "model": "new"}
    settings = load_settings(
        config=config, environ=env, _cli_models={"reasoning": new, "embedding": new}
    )
    assert settings.reasoning == settings.embedding == ModelEndpoint(target, "new")
    # Matching must include the URL path, even if the hostname stays the same.
    old = {"REASONING_ENDPOINT": target, "REASONING_API_KEY": "role-secret"}
    for url, expected in ((target, "role-secret"), (target + "/other", None)):
        actual = load_settings(
            environ=old, _cli_models={"reasoning": {"endpoint": url, "model": "new"}}
        )
        assert actual.reasoning == ModelEndpoint(url, "new", expected)


def test_cli_uses_an_unbound_role_key_but_never_an_unbound_shared_key() -> None:
    flags = {"endpoint": "https://example.invalid", "model": "new"}
    settings = load_settings(
        environ={
            "REASONING_API_KEY": "role-secret",
            "DEFAULT_MODELS_API_KEY": "secret",
        },
        _cli_models={"reasoning": flags, "embedding": flags},
    )
    assert settings.reasoning == ModelEndpoint(**flags, api_key="role-secret")
    assert settings.embedding == ModelEndpoint(**flags)


def test_cli_embedding_id_can_complete_shared_settings(tmp_path: Path) -> None:
    env = {
        "DEFAULT_MODELS_ENDPOINT": "https://shared.invalid",
        "DEFAULT_MODELS_MODEL": "chat",
        "DEFAULT_MODELS_API_KEY": "shared-secret",
    }
    flags = {"embedding": {"model": "vector"}}
    assert load_settings(environ=env).embedding is None
    assert load_settings(environ=env, _cli_models=flags).embedding == ModelEndpoint(
        "https://shared.invalid", "vector", "shared-secret"
    )
    config = tmp_path / "settings.toml"
    config.write_text(
        '[embedding]\nendpoint = "https://embed.invalid"\nmodel = "old"\n'
    )
    assert load_settings(
        config=config, environ=env, _cli_models=flags
    ).embedding == ModelEndpoint("https://embed.invalid", "vector")


@pytest.mark.parametrize(
    "option",
    [
        {"PY_ONTOLOGY_PORT": "-1"},
        {"PY_ONTOLOGY_PORT": "65536"},
        {"PY_ONTOLOGY_HOST": "0.0.0.0"},
        {"PY_ONTOLOGY_HOST": "::"},
        {"REASONING_MODEL": "incomplete"},
        {"RERANK_ENABLED": "true"},
        {"EMBED_ENDPOINT": "http://user:secret@host", "EMBED_MODEL": "invalid"},
        {"CONNECTION_STRINGS": "secret"},
    ],
)
def test_bad_options_never_echo_values(option: dict[str, str]) -> None:
    with pytest.raises(ValueError) as error:
        load_settings(environ=option)
    assert "secret" not in str(error.value)


def grant_public_read(path: Path) -> None:
    if os.name == "nt":
        import win32con
        import win32security as security

        info = security.DACL_SECURITY_INFORMATION
        descriptor = security.GetFileSecurity(str(path), info)
        acl = descriptor.GetSecurityDescriptorDacl()
        acl.AddAccessAllowedAce(
            security.ACL_REVISION,
            win32con.GENERIC_READ,
            security.ConvertStringSidToSid("S-1-1-0"),  # Everyone.
        )
        descriptor.SetSecurityDescriptorDacl(True, acl, False)
        security.SetFileSecurity(str(path), info, descriptor)
    else:
        path.chmod(0o755 if path.is_dir() else 0o644)


def test_instance_lock(tmp_path: Path) -> None:
    private = tmp_path / "data"
    with instance_lock(private):
        if os.name == "nt":
            with pytest.raises(PermissionError):
                (private / ".instance.lock").unlink()
        else:
            assert private.stat().st_mode & 0o777 == 0o700
        with (
            pytest.raises(RuntimeError, match="Another instance"),
            instance_lock(private),
        ):
            pytest.fail("Lock acquired twice")
        with instance_lock(tmp_path / "other"):
            pass
    with instance_lock(private):
        pass
    grant_public_read(private)
    with pytest.raises(PermissionError, match="private"), instance_lock(private):
        pytest.fail("Unprotected directory accepted")


def test_instance_lock_rejects_redirects(tmp_path: Path) -> None:
    private = tmp_path / "data"
    with instance_lock(private):
        pass
    redirect = tmp_path / "redirect"
    if os.name == "nt":
        import _winapi

        # A junction is a reparse point that does not require symlink privilege.
        _winapi.CreateJunction(str(private), str(redirect))
    else:
        redirect.symlink_to(private, target_is_directory=True)
    with pytest.raises(OSError), instance_lock(redirect):
        pytest.fail("Instance followed a redirected path")
