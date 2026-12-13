# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""Use the same question boundaries for the private index and chat resolver."""

from hashlib import sha256

MAX_LENGTH = 512


def clean(text: str) -> str:
    return " ".join(text.split()).rstrip("?.,!").strip()


def intent_hash(text: str) -> str:
    return sha256(clean(text).lower().encode()).hexdigest()


def prefixes(questions: tuple[str, ...]) -> dict[str, str]:
    """Index bounded word prefixes so unsupported suffixes still cause a refusal."""
    result = {}
    for question in questions:
        phrase = ""
        for word in clean(question).split():
            phrase = f"{phrase} {word}".strip()
            if len(phrase) > MAX_LENGTH:
                break
            result[intent_hash(phrase)] = phrase
    return result
