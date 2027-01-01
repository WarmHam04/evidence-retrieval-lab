"""Auditable 3-stage enterprise hybrid retrieval ablation over synthetic policy documents."""
from collections import Counter
from dataclasses import dataclass
import json
from math import log
from pathlib import Path
import re
import statistics

from retrieval import fuse, metrics, ranked, tokenize


@dataclass(frozen=True)
class PolicyDoc:
    key: str
    rev: int
    audience: str
    code: str
    title: str
    domain: str
    entities: tuple
    body: str


def expand_roles(roles, hierarchy):
    allowed = set()
    stack = [r for r in roles if r in hierarchy]
    while stack:
        cur = stack.pop()
        if cur in allowed:
            continue
        allowed.add(cur)
        parent = hierarchy.get(cur)
        if parent:
            stack.append(parent)
    return allowed


def normalize_aliases(text, aliases):
    normalized = text
    for src, dst in sorted(aliases.items(), key=lambda kv: -len(kv[0])):
        if src in normalized and dst not in normalized:
            normalized = normalized + " " + dst
    return normalized


def title_shingles(text):
    clean = re.sub(r"\s+", "", text.lower())
    if len(clean) < 3:
        return {clean} if clean else set()
    return {clean[i:i + 3] for i in range(len(clean) - 2)}


def weighted_bm25(docs, query_tokens, field_fn, min_match_ratio=0.0):
    if not docs or not query_tokens:
        return Counter()
    unique_q = sorted(set(query_tokens))
    min_should_match = max(1, int(len(unique_q) * min_match_ratio)) if min_match_ratio > 0 else 1
    doc_terms = {d.key: Counter(field_fn(d)) for d in docs}
    lengths = {k: sum(c.values()) for k, c in doc_terms.items()}
    mean_len = sum(lengths.values()) / max(1, len(docs)) or 1.0
    scores = Counter()
    matched_terms = Counter()
    for tok in unique_q:
        df = sum(tok in c for c in doc_terms.values())
        idf = log(1 + (len(docs) - df + 0.5) / (df + 0.5))
        for d in docs:
            tf = doc_terms[d.key][tok]
            if tf:
                matched_terms[d.key] += 1
                norm = 1.2 * (0.25 + 0.75 * lengths[d.key] / mean_len)
                scores[d.key] += idf * tf * 2.2 / (tf + norm)
    return Counter({k: v for k, v in scores.items() if matched_terms[k] >= min_should_match})


class EnterpriseAblationIndex:
    def __init__(self, bundle):
        self.aliases = bundle["aliases"]
        self.hierarchy = bundle["hierarchy"]
        self.latest = {}
        for raw in bundle["documents"]:
            doc = PolicyDoc(
                raw["key"], raw["rev"], raw["audience"], raw["code"],
                raw["title"], raw["domain"], tuple(raw["entities"]), raw["body"]
            )
            prev = self.latest.get(doc.key)
            if not prev or prev.rev < doc.rev:
                self.latest[doc.key] = doc

    def visible_docs(self, roles):
        scopes = expand_roles(roles, self.hierarchy)
        return [d for d in self.latest.values() if d.body and d.audience in scopes]

    def run_all_modes(self, roles, raw_query):
        visible = self.visible_docs(roles)
        if not visible:
            return {m: [] for m in ("body_bm25", "metadata_only", "plain_rrf", "three_stage_hybrid")}

        # Mode 1: plain body-only BM25 without alias normalization or field boosting.
        body_scores = weighted_bm25(visible, list(tokenize(raw_query)), lambda d: list(tokenize(d.body)))
        body_rank = ranked(body_scores)

        # Mode 2: structured metadata / entity tag overlap channel.
        norm_q = normalize_aliases(raw_query, self.aliases)
        q_tokens = set(tokenize(norm_q))
        meta_scores = {}
        for d in visible:
            meta_tokens = set(tokenize(" ".join([d.domain, *d.entities])))
            overlap = len(q_tokens & meta_tokens)
            if overlap:
                meta_scores[d.key] = overlap / max(1, len(meta_tokens))
        meta_rank = ranked(meta_scores)

        # Mode 3: unboosted RRF over plain body BM25 + raw metadata channel.
        plain_rrf = fuse(body_rank, meta_rank)

        # Mode 4: 3-stage hybrid retrieval
        # Stage 1: alias normalization + field boost (doc code x4, title x3, entities x2, body x1)
        #          + dynamic minimum_should_match candidate pruning.
        q_norm_list = list(tokenize(norm_q))
        ratio = 0.25 if len(set(q_norm_list)) >= 4 else 0.0
        boosted_bm25 = weighted_bm25(
            visible,
            q_norm_list,
            lambda d: (
                list(tokenize(d.code)) * 4
                + list(tokenize(d.title)) * 3
                + list(tokenize(" ".join(d.entities))) * 2
                + list(tokenize(d.body))
            ),
            min_match_ratio=ratio,
        )
        boosted_rank = ranked(boosted_bm25)

        # Stage 2: RRF aggregation across boosted multi-field lexical recall and structured entity channel.
        rrf_scores = Counter()
        for ch in (boosted_rank, meta_rank):
            for r, key in enumerate(ch, 1):
                rrf_scores[key] += 1.0 / (60 + r)

        # Stage 3: Title 3-gram shingle & exact document-code rerank refinement on top candidates.
        q_shingles = title_shingles(norm_q)
        doc_by_key = {d.key: d for d in visible}
        reranked = {}
        for key, base_score in rrf_scores.items():
            d = doc_by_key[key]
            bonus = 0.0
            if d.code.lower() in norm_q.lower():
                bonus += 0.025
            t_shingles = title_shingles(d.title)
            if q_shingles and t_shingles:
                bonus += 0.008 * (len(q_shingles & t_shingles) / len(t_shingles))
            reranked[key] = base_score + bonus

        return {
            "body_bm25": body_rank,
            "metadata_only": meta_rank,
            "plain_rrf": plain_rrf,
            "three_stage_hybrid": ranked(reranked),
        }


def evaluate_ablation(bundle):
    idx = EnterpriseAblationIndex(bundle)
    per_query = []
    for item in bundle["queries"]:
        modes = idx.run_all_modes(item["roles"], item["query"])
        for mode, order in modes.items():
            m = metrics(order, item["gold"], k=5)
            per_query.append({
                "id": item["id"],
                "mode": mode,
                "top3": [f"{k}@{idx.latest[k].rev}" for k in order[:3]],
                **m,
            })
    summary = {}
    for mode in ("body_bm25", "metadata_only", "plain_rrf", "three_stage_hybrid"):
        rows = [r for r in per_query if r["mode"] == mode]
        summary[mode] = {
            "queries": len(rows),
            "hit1_count": sum(r["hit1"] for r in rows),
            "hit1": round(statistics.mean(r["hit1"] for r in rows), 4),
            "recall5": round(statistics.mean(r["recall"] for r in rows), 4),
            "mrr": round(statistics.mean(r["rr"] for r in rows), 4),
            "ndcg5": round(statistics.mean(r["ndcg"] for r in rows), 4),
        }
    return {"summary": summary, "rows": per_query}


if __name__ == "__main__":
    fixture_path = Path(__file__).with_name("ablation_fixtures.json")
    report = evaluate_ablation(json.loads(fixture_path.read_text(encoding="utf-8")))
    print("mode                 Hit@1 (n/17)  Recall@5  MRR     nDCG@5")
    for mode, s in report["summary"].items():
        print(f"{mode:20} {s['hit1']:.4f} ({s['hit1_count']:2d}/{s['queries']})  "
              f"{s['recall5']:.4f}    {s['mrr']:.4f}  {s['ndcg5']:.4f}")
