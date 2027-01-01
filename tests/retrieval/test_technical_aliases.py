"""Lightweight query expansion must preserve lexical search and source scope."""

# cspell:ignoreRegExp /[А-Яа-яЁё]+/g

from pathlib import Path

import pytest

from cortex.retrieval.bm25 import rank
from cortex.retrieval.memory_searcher import MemoryBankSearcher
from cortex.retrieval.technical_aliases import (
    expand_technical_query,
    rank_project_memory,
)
from cortex.tools.context.l3_deep_search import build_l3


def test_expansion_is_deterministic_and_preserves_original() -> None:
    query = "Проверка файлов и восстановление файла"
    expanded = expand_technical_query(query)
    assert expanded.startswith(query + " ")
    assert {"check", "verify", "file", "restore", "recovery"} <= set(expanded.split())
    assert expanded.split().count("file") == 1
    assert expand_technical_query(query) == expanded
    assert expand_technical_query("English query") == "English query"
    assert expand_technical_query("абракадабра") == "абракадабра"


@pytest.mark.parametrize("query", ["SQLite transaction", "Проверка backup_state"])
def test_exact_identifier_and_english_query_use_original_bm25(query: str) -> None:
    corpus = ["backup_state contains an exact transaction.", "Verify SQLite data."]
    assert rank_project_memory(query, corpus) == rank(query, corpus)


def test_mixed_query_without_literal_identifier_expands() -> None:
    corpus = ["Verify archive storage and recovery.", "Unrelated report contents."]
    assert rank_project_memory("Проверить архив missing_id", corpus)[0][0] == 0


@pytest.mark.asyncio
async def test_retrieval_uses_current_local_sources_and_filter(tmp_path: Path) -> None:
    root = tmp_path / "first"
    memory = root / ".cortex" / "memory-bank"
    memory.mkdir(parents=True)
    target = memory / "restore.md"
    _ = target.write_text(
        "# Recovery\n\nRestore verified archive files after corruption."
    )
    _ = (memory / "other.md").write_text(
        "# Other\n\nBuild the application from source."
    )
    query = "Восстановить архив"
    results = MemoryBankSearcher(root).search(query, file_filter=["restore.md"])
    assert (
        results
        and results[0].source.endswith("restore.md")
        and results[0].start_line == 3
    )
    deep = await build_l3(root, query)
    assert any(source.endswith("restore.md") for source in deep.sources)
    assert not MemoryBankSearcher(tmp_path / "second").search(query)
    _ = target.write_text("# Other\n\nUnrelated system interface information.")
    assert not MemoryBankSearcher(root).search(query, file_filter=["restore.md"])
