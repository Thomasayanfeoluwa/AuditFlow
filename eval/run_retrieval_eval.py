"""Phase 9 Retrieval Evaluation & Embedding Model Benchmark.

Evaluates 4 embedding models + Hybrid Search + Optional NVIDIA Reranker on the
40-question dataset in `eval/questions.json` against PDFs in `eval/retrieval_docs/`
and `eval/docs/`.

Metrics reported:
- hit@1 (overall, exact_value, paraphrase)
- hit@3 (overall, exact_value, paraphrase)
- MRR (Mean Reciprocal Rank)
- Calibrated threshold & Refusal accuracy (on no_answer) + False-refusal rate
- Query latency (ms) & estimated cost per 1,000 chunks

"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.parsers.pdf import parse as parse_pdf
from app.retrieval.embed import embed_documents, embed_query, embed_texts
from app.retrieval.hybrid import (
    _build_or_tsquery,
    reciprocal_rank_fusion,
    rerank_chunks,
)
from app.retrieval.store import RetrievedChunk, chunk_parsed_document

BASE = Path(__file__).resolve().parent
QUESTIONS_FILE = BASE / "questions.json"
RETRIEVAL_DOCS_DIR = BASE / "retrieval_docs"
EVAL_DOCS_DIR = BASE / "docs"
RESULTS_DIR = BASE / "results"


@dataclass(frozen=True)
class CorpusChunk:
    chunk_id: uuid.UUID
    filename: str
    page_number: int
    position: int
    text: str


@dataclass(frozen=True)
class QuestionCase:
    id: str
    group: str
    question: str
    expected_file: str | None
    expected_page: int | None
    expected_substring: str | None
    notes: str = ""


@dataclass
class EvalSummary:
    label: str
    provider: str
    model: str
    dimensions: int
    used_hybrid: bool
    reranker_model: str | None
    hit_at_1: float
    hit_at_3: float
    mrr: float
    exact_hit_at_1: float
    paraphrase_hit_at_1: float
    calibrated_threshold: float
    refusal_accuracy: float
    false_refusal_rate: float
    max_no_answer_score: float
    min_answerable_score: float
    avg_query_latency_ms: float
    embed_1k_chunks_ms: float
    est_cost_per_1k_chunks_usd: float
    licence: str
    misses: list[dict[str, Any]]


def load_questions(path: Path = QUESTIONS_FILE) -> list[QuestionCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [QuestionCase(**item) for item in raw]


def load_corpus_chunks() -> list[CorpusChunk]:
    """Load and page-chunk all PDFs in eval/retrieval_docs and eval/docs."""
    pdf_paths: list[Path] = []
    if RETRIEVAL_DOCS_DIR.exists():
        pdf_paths.extend(sorted(RETRIEVAL_DOCS_DIR.glob("*.pdf")))
    if EVAL_DOCS_DIR.exists():
        pdf_paths.extend(sorted(EVAL_DOCS_DIR.glob("*.pdf")))

    corpus: list[CorpusChunk] = []
    for path in pdf_paths:
        parsed = parse_pdf(path)
        for ch in chunk_parsed_document(parsed, chunk_size=800, overlap=150):
            corpus.append(
                CorpusChunk(
                    chunk_id=uuid.uuid5(
                        uuid.NAMESPACE_DNS,
                        f"{path.name}:{ch.page_number}:{ch.position}",
                    ),
                    filename=path.name,
                    page_number=ch.page_number,
                    position=ch.position,
                    text=ch.text,
                )
            )
    return corpus


def _to_retrieved(
    chunk: CorpusChunk, score: float, model_name: str
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.chunk_id,
        record_id=chunk.chunk_id,
        document_id=chunk.chunk_id,
        filename=chunk.filename,
        vendor=None,
        invoice_number=None,
        page_number=chunk.page_number,
        position=chunk.position,
        chunk_text=chunk.text,
        score=score,
        embedding_model=model_name,
    )


def _cosine_dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _keyword_rank_corpus(
    query: str,
    corpus: list[CorpusChunk],
    model_name: str,
    top_k: int = 15,
) -> list[RetrievedChunk]:
    """In-memory equivalent of PostgreSQL keyword search for fair evals."""
    _, tokens = _build_or_tsquery(query)
    if not tokens:
        return []
    scored: list[tuple[float, CorpusChunk]] = []
    for ch in corpus:
        lower = ch.text.lower()
        word_hits = 0
        for tok in tokens:
            if re.search(rf"\b{re.escape(tok)}\b", lower):
                word_hits += 1
            elif tok in lower:
                word_hits += 0.5
        if word_hits > 0:
            coverage = word_hits / len(tokens)
            scored.append((min(1.0, coverage), ch))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        _to_retrieved(ch, score, model_name) for score, ch in scored[:top_k]
    ]


def _normalize_ws(text: str) -> str:
    return " ".join((text or "").lower().split())


def _is_chunk_hit(chunk: RetrievedChunk, case: QuestionCase) -> bool:
    if case.expected_file is None:
        return False
    if chunk.filename != case.expected_file:
        return False
    if case.expected_page is not None and chunk.page_number != case.expected_page:
        return False

    return not (
        case.expected_substring
        and _normalize_ws(case.expected_substring)
        not in _normalize_ws(chunk.chunk_text)
    )


def calibrate_threshold(
    answerable_scores: list[float],
    no_answer_scores: list[float],
) -> tuple[float, float, float]:
    """Find the threshold maximizing balanced accuracy on answerable vs no_answer."""
    if not answerable_scores or not no_answer_scores:
        return 0.35, 1.0, 0.0

    best_t = 0.35
    best_score = -1.0
    best_refusal_acc = 0.0
    best_false_ref = 1.0

    # Sweep thresholds cleanly across [0.10, 0.90]
    for step in range(10, 91):
        t = round(step / 100.0, 2)
        refusal_acc = sum(1 for s in no_answer_scores if s < t) / len(
            no_answer_scores
        )
        false_ref = sum(1 for s in answerable_scores if s < t) / len(
            answerable_scores
        )
        balanced = (refusal_acc + (1.0 - false_ref)) / 2.0
        if balanced > best_score:
            best_score = balanced
            best_t = t
            best_refusal_acc = refusal_acc
            best_false_ref = false_ref

    return best_t, best_refusal_acc, best_false_ref


def _estimate_cost_per_1k(provider: str, model: str, total_tokens: int, n_chunks: int) -> float:
    if provider == "local":
        return 0.0
    if n_chunks <= 0:
        return 0.0
    tokens_per_1k = (total_tokens / n_chunks) * 1000.0
    # Public reference rates (free-tier keys cost $0; standard API list rates shown if billed)
    if provider == "gemini":
        # Google Gemini embedding standard rate ~$0.15 per 1M tokens (~$0.00015 / 1k tokens)
        return round((tokens_per_1k / 1_000_000.0) * 0.15, 5)
    # NVIDIA NIM prototype tier is $0
    return 0.0


def evaluate_candidate(
    *,
    label: str,
    provider: str,
    model: str,
    dimensions: int,
    licence: str,
    corpus: list[CorpusChunk],
    questions: list[QuestionCase],
    use_hybrid: bool = False,
    reranker_model: str | None = None,
    rerank_pace_seconds: float = 1.6,
    cached_doc_vectors: list[list[float]] | None = None,
    cached_doc_latency_ms: float | None = None,
    cached_doc_tokens: int | None = None,
    cached_query_vectors: list[list[float]] | None = None,
    cached_query_latency_ms: float | None = None,
) -> tuple[EvalSummary, dict[str, Any]]:
    """Run retrieval evaluation for one candidate configuration."""
    if cached_doc_vectors is not None:
        doc_vectors = cached_doc_vectors
        doc_latency_ms = cached_doc_latency_ms or 0.0
        doc_tokens = cached_doc_tokens or 0
    else:
        doc_texts = [c.text for c in corpus]
        doc_vectors = []
        doc_latency_ms = 0.0
        doc_tokens = 0
        # Batch cleanly in chunks of 20 to avoid payload limits
        for i in range(0, len(doc_texts), 20):
            batch = embed_documents(
                doc_texts[i : i + 20],
                provider=provider,
                model=model,
                dimensions=dimensions,
            )
            doc_vectors.extend(batch.vectors)
            doc_latency_ms += batch.latency_ms
            doc_tokens += batch.input_tokens

    if cached_query_vectors is not None:
        query_vectors = cached_query_vectors
        avg_q_ms = cached_query_latency_ms or 0.0
    else:
        q_texts = [q.question for q in questions]
        q_batch = embed_texts(
            q_texts,
            role="query",
            provider=provider,
            model=model,
            dimensions=dimensions,
        )
        query_vectors = q_batch.vectors

        # Measure real single-query latency with 3 warm queries
        single_times: list[float] = []
        for sample_q in q_texts[:3]:
            qb = embed_query(
                sample_q, provider=provider, model=model, dimensions=dimensions
            )
            single_times.append(qb.latency_ms)
        avg_q_ms = sum(single_times) / max(1, len(single_times))

    answerable = [q for q in questions if q.group != "no_answer"]
    exact_hits_1 = 0
    exact_total = 0
    para_hits_1 = 0
    para_total = 0
    hit_1_count = 0
    hit_3_count = 0
    mrr_sum = 0.0
    answerable_top1_scores: list[float] = []
    no_answer_top1_scores: list[float] = []
    misses: list[dict[str, Any]] = []
    rerank_latencies: list[float] = []

    for idx, q in enumerate(questions):
        q_vec = query_vectors[idx]
        scored_vec = [
            (_cosine_dot(q_vec, d_vec), corpus[i])
            for i, d_vec in enumerate(doc_vectors)
        ]
        scored_vec.sort(key=lambda pair: pair[0], reverse=True)
        vec_top = [
            _to_retrieved(ch, max(0.0, min(1.0, sc)), model)
            for sc, ch in scored_vec[:15]
        ]

        if use_hybrid:
            kw_top = _keyword_rank_corpus(q.question, corpus, model, top_k=15)
            ranked = reciprocal_rank_fusion(vec_top, kw_top, top_k=10)
        else:
            ranked = vec_top[:10]

        if reranker_model:
            if idx > 0 and rerank_pace_seconds > 0:
                time.sleep(rerank_pace_seconds)
            t0 = time.perf_counter()
            ranked, used_rr = rerank_chunks(
                q.question, ranked[:6], model=reranker_model, top_k=5
            )
            if used_rr:
                rerank_latencies.append((time.perf_counter() - t0) * 1000.0)
        else:
            ranked = ranked[:5]

        top_score = ranked[0].score if ranked else 0.0
        if q.group == "no_answer":
            no_answer_top1_scores.append(top_score)
            continue

        answerable_top1_scores.append(top_score)
        first_hit_rank: int | None = None
        for rank_i, ch in enumerate(ranked[:5], start=1):
            if _is_chunk_hit(ch, q):
                first_hit_rank = rank_i
                break

        if first_hit_rank == 1:
            hit_1_count += 1
        if first_hit_rank is not None and first_hit_rank <= 3:
            hit_3_count += 1
        if first_hit_rank is not None:
            mrr_sum += 1.0 / first_hit_rank
        else:
            misses.append(
                {
                    "id": q.id,
                    "group": q.group,
                    "question": q.question,
                    "expected": f"{q.expected_file} p.{q.expected_page}",
                    "got_top1": (
                        f"{ranked[0].filename} p.{ranked[0].page_number}"
                        if ranked
                        else "none"
                    ),
                }
            )

        if q.group == "exact_value":
            exact_total += 1
            if first_hit_rank == 1:
                exact_hits_1 += 1
        elif q.group == "paraphrase":
            para_total += 1
            if first_hit_rank == 1:
                para_hits_1 += 1

    cal_t, ref_acc, false_ref = calibrate_threshold(
        answerable_top1_scores, no_answer_top1_scores
    )
    n_ans = max(1, len(answerable))
    n_chunks = max(1, len(corpus))
    extra_rr_ms = (
        sum(rerank_latencies) / len(rerank_latencies)
        if rerank_latencies
        else 0.0
    )

    summary = EvalSummary(
        label=label,
        provider=provider,
        model=model,
        dimensions=len(doc_vectors[0]) if doc_vectors else dimensions,
        used_hybrid=use_hybrid,
        reranker_model=reranker_model,
        hit_at_1=round(hit_1_count / n_ans, 4),
        hit_at_3=round(hit_3_count / n_ans, 4),
        mrr=round(mrr_sum / n_ans, 4),
        exact_hit_at_1=round(exact_hits_1 / max(1, exact_total), 4),
        paraphrase_hit_at_1=round(para_hits_1 / max(1, para_total), 4),
        calibrated_threshold=cal_t,
        refusal_accuracy=round(ref_acc, 4),
        false_refusal_rate=round(false_ref, 4),
        max_no_answer_score=round(max(no_answer_top1_scores, default=0.0), 4),
        min_answerable_score=round(min(answerable_top1_scores, default=0.0), 4),
        avg_query_latency_ms=round(avg_q_ms + extra_rr_ms, 1),
        embed_1k_chunks_ms=round((doc_latency_ms / n_chunks) * 1000.0, 1),
        est_cost_per_1k_chunks_usd=_estimate_cost_per_1k(
            provider, model, doc_tokens, len(corpus)
        ),
        licence=licence,
        misses=misses,
    )
    cache = {
        "doc_vectors": doc_vectors,
        "doc_latency_ms": doc_latency_ms,
        "doc_tokens": doc_tokens,
        "query_vectors": query_vectors,
        "query_latency_ms": avg_q_ms,
    }
    return summary, cache


def run_full_benchmark(
    *,
    offline_only: bool = False,
    reranker_model: str = "nvidia/nemotron-3.5-rerank-1b",
) -> list[EvalSummary]:
    corpus = load_corpus_chunks()
    questions = load_questions()
    print(f"Loaded {len(corpus)} chunks across PDFs and {len(questions)} questions.")

    candidates = [
        (
            "all-MiniLM-L6-v2 (baseline)",
            "local",
            "sentence-transformers/all-MiniLM-L6-v2",
            384,
            "Apache-2.0",
        ),
    ]
    if not offline_only:
        candidates.extend(
            [
                (
                    "Gemini gemini-embedding-2 (1536)",
                    "gemini",
                    "gemini-embedding-2",
                    1536,
                    "Proprietary API",
                ),
                (
                    "Gemini gemini-embedding-001 (1536)",
                    "gemini",
                    "gemini-embedding-001",
                    1536,
                    "Proprietary API",
                ),
                (
                    "NVIDIA nemotron-3.5-embed-1b (1024)",
                    "nvidia",
                    "nvidia/nemotron-3.5-embed-1b",
                    1024,
                    "NVIDIA NIM",
                ),
            ]
        )

    results: list[EvalSummary] = []
    caches: dict[str, dict[str, Any]] = {}
    for label, prov, mod, dims, lic in candidates:
        print(f"Evaluating: {label} ...")
        summary, cache = evaluate_candidate(
            label=label,
            provider=prov,
            model=mod,
            dimensions=dims,
            licence=lic,
            corpus=corpus,
            questions=questions,
        )
        results.append(summary)
        caches[label] = cache

    # Pick best base embedding model by hit@1, then hit@3, then MRR
    best = max(results, key=lambda r: (r.hit_at_1, r.hit_at_3, r.mrr))
    best_cache = caches[best.label]
    print(f"Best base model: {best.label} (hit@1={best.hit_at_1:.3f})")

    # Test Best + Hybrid Search
    hybrid_summary, _ = evaluate_candidate(
        label=f"{best.label} + hybrid",
        provider=best.provider,
        model=best.model,
        dimensions=best.dimensions,
        licence=best.licence,
        corpus=corpus,
        questions=questions,
        use_hybrid=True,
        cached_doc_vectors=best_cache["doc_vectors"],
        cached_doc_latency_ms=best_cache["doc_latency_ms"],
        cached_doc_tokens=best_cache["doc_tokens"],
        cached_query_vectors=best_cache["query_vectors"],
        cached_query_latency_ms=best_cache["query_latency_ms"],
    )
    results.append(hybrid_summary)

    # Test Best + Hybrid + Reranker (when online)
    if not offline_only and reranker_model:
        print(f"Evaluating: {best.label} + hybrid + {reranker_model} ...")
        rerank_summary, _ = evaluate_candidate(
            label=f"{best.label} + hybrid + rerank",
            provider=best.provider,
            model=best.model,
            dimensions=best.dimensions,
            licence=best.licence,
            corpus=corpus,
            questions=questions,
            use_hybrid=True,
            reranker_model=reranker_model,
            cached_doc_vectors=best_cache["doc_vectors"],
            cached_doc_latency_ms=best_cache["doc_latency_ms"],
            cached_doc_tokens=best_cache["doc_tokens"],
            cached_query_vectors=best_cache["query_vectors"],
            cached_query_latency_ms=best_cache["query_latency_ms"],
        )
        results.append(rerank_summary)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = RESULTS_DIR / "retrieval_eval_latest.json"
    out_file.write_text(
        json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8"
    )
    print(f"\nSaved results to {out_file}")
    _print_table(results)
    return results


def _print_table(results: list[EvalSummary]) -> None:
    print(
        "\n| Model | hit@1 | hit@3 | MRR | Exact@1 | Para@1 | "
        "Thresh | Refusal Acc | False Ref | Latency (ms) | Cost/1k |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in results:
        print(
            f"| {r.label} | {r.hit_at_1:.3f} | {r.hit_at_3:.3f} | {r.mrr:.3f} | "
            f"{r.exact_hit_at_1:.3f} | {r.paraphrase_hit_at_1:.3f} | "
            f"{r.calibrated_threshold:.2f} | {r.refusal_accuracy:.3f} | "
            f"{r.false_refusal_rate:.3f} | {r.avg_query_latency_ms:.1f} | "
            f"${r.est_cost_per_1k_chunks_usd:.5f} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 9 retrieval eval")
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="Run only the local all-MiniLM-L6-v2 baseline + hybrid",
    )
    parser.add_argument(
        "--reranker",
        default="nvidia/nemotron-3.5-rerank-1b",
        help="NVIDIA reranker model ID",
    )
    args = parser.parse_args()
    run_full_benchmark(
        offline_only=args.offline_only,
        reranker_model=args.reranker,
    )


if __name__ == "__main__":
    main()
