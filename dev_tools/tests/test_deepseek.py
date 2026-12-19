# SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
# SPDX-License-Identifier: Apache-2.0

"""Exercise the local DeepSeek adapter without contacting a provider."""

from pathlib import Path

import pytest

from py_ontology.config import ModelEndpoint, load_settings

URL = "https://api.deepseek.com"
MODEL = "deepseek-flash"


def test_explicit_modes_and_inherited_endpoint(tmp_path: Path) -> None:
    file = tmp_path / "settings.toml"
    file.write_text(f"""
    [reasoning]
    endpoint = "{URL}"
    model = "{MODEL}"
    thinking = "disabled"
    """)
    settings = load_settings(config=file, environ={})
    assert (
        settings.reasoning
        == settings.non_reasoning
        == ModelEndpoint(URL, MODEL, thinking="disabled")
    )
    settings = load_settings(
        environ={
            "DEFAULT_MODELS_ENDPOINT": URL,
            "DEFAULT_MODELS_MODEL": MODEL,
            "DEFAULT_MODELS_API_KEY": "secret",
            "REASONING_THINKING": "enabled",
            "NON_REASONING_THINKING": "disabled",
            "EMBED_ENDPOINT": "http://localhost:8070",
            "EMBED_MODEL": "local",
        }
    )
    assert settings.reasoning == ModelEndpoint(URL, MODEL, "secret", "enabled")
    assert settings.non_reasoning == ModelEndpoint(URL, MODEL, "secret", "disabled")
    assert settings.embedding == ModelEndpoint("http://localhost:8070", "local")
    assert "secret" not in repr(settings)


def test_thinking_requires_official_https_chat_endpoint() -> None:
    for url in ("http://api.deepseek.com", URL + ".example.org", URL + "?key=secret"):
        with pytest.raises(ValueError):
            ModelEndpoint(url, MODEL, thinking="disabled")
    assert not ModelEndpoint("https://example.org", MODEL).deepseek
    with pytest.raises(ValueError, match="Only chat models"):
        load_settings(
            environ={}, embedding=ModelEndpoint(URL, MODEL, thinking="enabled")
        )
    with pytest.raises(ValueError, match="thinking"):
        load_settings(
            environ={
                "REASONING_ENDPOINT": URL,
                "REASONING_MODEL": MODEL,
                "REASONING_THINKING": "false",
            }
        )
