# SPDX-License-Identifier: Apache-2.0

"""Check the configured models before starting the Chinook frontend."""

from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from auto_ontology.utils.embedding import embed_texts, get_embed_params
from auto_ontology.utils.llm_invoke import (
    get_llm_client,
    safe_invoke_with_structured_output,
)
from auto_ontology.vdb.postgres import get_embed_dimensions


class LookupTable(BaseModel):
    """Look up a table by name."""

    name: str


class TableCount(BaseModel):
    table_count: int


def check_embeddings() -> None:
    expected = get_embed_dimensions()
    params = get_embed_params()
    for input_type, sample in (
        ("query", "Which customers bought tracks?"),
        ("passage", "The track table lists the songs in the collection."),
    ):
        (vector,) = embed_texts([sample], params, input_type, timeout=20, retries=0)
        if vector is None:
            raise SystemExit(f"Embedding model returned no {input_type} vector.")
        if len(vector) != expected:
            raise SystemExit(
                f"The {input_type} vector has {len(vector)} dimensions, "
                f"but EMBED_DIMENSIONS expects {expected}. Check EMBED_MODEL and EMBED_DIMENSIONS."
            )
        print(f"{input_type} embedding: {len(vector)} dimensions")


def check_chat() -> None:
    llm = get_llm_client(max_tokens=1024)
    tool_result = llm.bind_tools([LookupTable]).invoke(
        [HumanMessage(content="Call LookupTable once with name track.")]
    )
    assert any(
        call["args"].get("name", "").lower() == "track"
        for call in tool_result.tool_calls
    )
    count = safe_invoke_with_structured_output(
        llm,
        [HumanMessage(content="Return a JSON object with table_count equal to 11.")],
        TableCount,
    )
    assert count.table_count == 11


if __name__ == "__main__":
    check_embeddings()
    check_chat()
    print("Local model preflight passed.")
