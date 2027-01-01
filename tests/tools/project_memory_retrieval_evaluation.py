"""Reproduce local retrieval baselines from immutable project references."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from cortex.experience.embedding_math import cosine_similarity, pack_vector
from cortex.experience.encoder import HashingEncoder
from cortex.experience.models import ExperienceTask
from cortex.retrieval.bm25 import rank
from cortex.retrieval.chunker import TextChunk, chunk_markdown
from cortex.retrieval.technical_aliases import rank_project_memory

FIXTURE = Path(__file__).parents[1] / "fixtures/project_memory_retrieval_eval.json"
Method = Literal["bm25", "hashing", "hybrid", "lexical"]


class Document(BaseModel):
    path: str
    sha256: str


class Query(BaseModel):
    query: str
    group: str
    path: str
    headings: list[str]


class Project(BaseModel):
    revision: str
    documents: list[Document]
    queries: list[Query]


class Evaluation(BaseModel):
    projects: dict[str, Project]


class QueryResult(BaseModel):
    group: str
    query: str
    first_rank: int
    milliseconds: float
    references: list[str]


def _read(root: Path, revision: str, doc: Document) -> bytes:
    result = subprocess.run(
        ["git", "show", f"{revision}:{doc.path}"],
        cwd=root,
        check=True,
        capture_output=True,
        timeout=10,
    ).stdout
    if hashlib.sha256(result).hexdigest() != doc.sha256:
        raise ValueError(f"Source digest mismatch: {doc.path}")
    return result


def _load(root: Path, project: Project) -> list[TextChunk]:
    return [
        chunk
        for document in project.documents
        for chunk in chunk_markdown(
            _read(root, project.revision, document).decode("utf-8"),
            source=document.path,
        )
    ]


class Baselines:
    """Reuse project BM25, feature hashing, and existing score fusion."""

    def __init__(self, chunks: list[TextChunk]) -> None:
        self.chunks = chunks
        self.texts = [chunk.text for chunk in chunks]
        self.encoder = HashingEncoder()
        self.vectors = [self.encoder.encode(text) for text in self.texts]
        self.tasks = [
            ExperienceTask(id=str(index), spec=text)
            for index, text in enumerate(self.texts)
        ]

    def search(self, query: str, method: Method) -> list[int]:
        if method == "lexical":
            return [
                index for index, _ in rank_project_memory(query, self.texts, top_k=10)
            ]
        if method == "bm25":
            return [index for index, _ in rank(query, self.texts, top_k=10)]
        from cortex.experience.hybrid_rank import hybrid_scores

        vector = self.encoder.encode(query)
        similarities = {
            str(index): cosine_similarity(vector, candidate)
            for index, candidate in enumerate(self.vectors)
        }
        scores = (
            similarities
            if method == "hashing"
            else hybrid_scores(query, self.tasks, similarities)
        )
        return [
            int(key)
            for key, _ in sorted(scores.items(), key=lambda entry: -entry[1])[:10]
        ]


def _measure(baselines: Baselines, query: Query, method: Method) -> QueryResult:
    start = time.perf_counter()
    indices = baselines.search(query.query, method)
    elapsed = (time.perf_counter() - start) * 1000
    ranked = [baselines.chunks[index] for index in indices]
    first = next(
        (
            index
            for index, chunk in enumerate(ranked, 1)
            if chunk.source == query.path and chunk.heading in query.headings
        ),
        0,
    )
    return QueryResult(
        group=query.group,
        query=query.query,
        first_rank=first,
        milliseconds=elapsed,
        references=[f"{item.source}:{item.start_line}" for item in ranked],
    )


def _quantify(results: list[QueryResult]) -> dict[str, float]:
    times = sorted(result.milliseconds for result in results)
    return {
        "queries": len(results),
        "recall_at_5": sum(0 < r.first_rank <= 5 for r in results) / len(results),
        "mrr_at_10": sum(1 / r.first_rank for r in results if r.first_rank)
        / len(results),
        "p50_ms": statistics.median(times),
        "p95_ms": times[min(len(times) - 1, (95 * len(times) + 99) // 100 - 1)],
    }


def _report(results: list[QueryResult]) -> dict[str, dict[str, float]]:
    groups = sorted({result.group for result in results})
    return {
        "all": _quantify(results),
        **{
            group: _quantify([r for r in results if r.group == group])
            for group in groups
        },
        "paraphrase": _quantify([r for r in results if r.group != "exact"]),
    }


def evaluate(
    evaluation: Evaluation, roots: dict[str, Path], fixture: Path = FIXTURE
) -> dict[str, object]:
    methods: tuple[Method, ...] = ("bm25", "hashing", "hybrid", "lexical")
    outcomes: dict[Method, list[QueryResult]] = {method: [] for method in methods}
    metadata: dict[str, object] = {}
    for name, project in evaluation.projects.items():
        start = time.perf_counter()
        chunks = _load(roots[name], project)
        load_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        baselines = Baselines(chunks)
        index_ms = (time.perf_counter() - start) * 1000
        metadata[name] = {
            "chunks": len(chunks),
            "load_ms": load_ms,
            "hash_index_ms": index_ms,
            "hash_packed_bytes": sum(len(pack_vector(v)) for v in baselines.vectors),
        }
        for method in methods:
            outcomes[method].extend(
                _measure(baselines, q, method) for q in project.queries
            )
    return {
        "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "corpus": metadata,
        "metrics": {key: _report(values) for key, values in outcomes.items()},
        "results": {
            key: [v.model_dump() for v in values] for key, values in outcomes.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--cortex-root", type=Path, required=True)
    _ = parser.add_argument("--other-root", type=Path)
    _ = parser.add_argument("--fixture", type=Path, default=FIXTURE)
    args = parser.parse_args()
    fixture = Path(str(args.fixture))
    evaluation = Evaluation.model_validate_json(fixture.read_bytes())
    roots = {"Cortex": Path(str(args.cortex_root))}
    if args.other_root:
        (other,) = set(evaluation.projects) - set(roots)
        roots[other] = Path(str(args.other_root))
    result = evaluate(evaluation, roots, fixture)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
