# Evidence Retrieval Lab

> Test whether a search system returns the right source, respects access rules and keeps deleted documents out of the index. Every example uses synthetic data.

[![Retrieval checks](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml/badge.svg)](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml)

**Quick links:** [Interactive Citation Replay](enterprise/replay.html) · [中文演示与验收](enterprise/README.md) · [Spring Boot Service](enterprise/src/main/java/lab/Service.java) · [3-Tier RLS & Materialized View](enterprise/schema.sql) · [End-to-End Smoke & SQL Guard](enterprise/smoke.py) · [Batch Stress Test](enterprise/stress.py) · [3-Stage Hybrid Ablation](ablation.py)

## Start with a failure case

A query mentions both travel and cancellation. Expanding the cancellation term promotes an archive rule above the intended travel policy. Inspect [query 17](ablation_fixtures.json) and compare the rankings from four retrieval pipelines.

| Synthetic benchmark · 17 queries | Body BM25 | Metadata | Plain RRF | Three-stage hybrid |
| --- | ---: | ---: | ---: | ---: |
| Correct first result | 8 | 13 | 11 | 16 |

These hand-built cases test specific failure modes. They cannot estimate production accuracy.

```sh
# Offline, Python 3.9+ with no extra packages
python3 -m unittest -v
python3 ablation.py
```

**Follow a citation through the system** · [Versioned ingestion](enterprise/README.md) → [row visibility](enterprise/schema.sql) → [retrieval](enterprise/src/main/java/lab/Service.java) → [citation replay](enterprise/replay.html). The service uses live embedding search. The offline fixture suite is a separate, deterministic test.

---

## 1. Enterprise document ingestion, 3-tier RLS & hybrid search (`enterprise/`)

A disposable Spring Boot + RabbitMQ + PostgreSQL (`pgvector`) integration stack built exclusively on synthetic policy documents:

- **Versioned queue ingestion & backpressure** — publishes structured document updates/deletes to RabbitMQ (`confirmSelect`, manual ack, `prefetch=1`, dead-letter queue `synthetic.documents.failed`). The indexer applies monotonic revision fencing (`rev` CAS + tombstone deletion) and 50-chunk JDBC batch writes in one transaction so late or redelivered v1 messages never resurrect deleted or superseded v2 records.
- **3-tier org RLS, materialized permission view & Text2SQL guard** — `enterprise/schema.sql` models a 3-level hierarchy (`gd_prov` → `gz_city` → `th_county` → `staff`) plus functional departments (`finance`, `lab`) in a recursive-CTE materialized view (`role_scope_mv`). PostgreSQL Row-Level Security enforces **default-deny** (0 rows when session claims are empty) and **multi-role set union** (e.g., `gz_city,finance`), blocking over-privileged unfiltered `SELECT` queries (`/unfiltered-sql`) at the database layer before ranking.
- **Parallel hybrid retrieval** — `CompletableFuture` runs Chinese bigram BM25 and `pgvector` cosine similarity (`BAAI/bge-small-zh-v1.5`, 512-D normalized CLS) concurrently over RLS-visible rows, merges ranks via RRF (`k=60`), and checks top citations against [enterprise/replay.html](enterprise/replay.html) in CI.

```sh
# Requires Java 21, Maven 3.8+, Docker Compose v2, and Python 3.9+
sh enterprise/run.sh
```

---

## 2. Offline retrieval counterexamples & 3-stage hybrid ablation

Zero external dependencies (Python 3.9+ standard library only). All documents, document numbers, roles, visual attributes, and relevance labels are synthetic—no client records or proprietary code are included.

```bash
git clone https://github.com/WarmHam04/evidence-retrieval-lab.git
cd evidence-retrieval-lab
python3 -m unittest -v
python3 retrieval.py | diff -u results.txt -
python3 ablation.py
```

### A. Three-stage hybrid retrieval ablation ([ablation.py](ablation.py) · [ablation_fixtures.json](ablation_fixtures.json))

Evaluates 17 synthetic enterprise queries (document codes such as `粤虚档〔2026〕15号`, colloquial domain aliases, title phrases, 3-tier org inheritance, multi-role union, and sibling distractors):

| Configuration | Hit@1 | Recall@5 | MRR | nDCG@5 | Notes |
| --- | :---: | :---: | :---: | :---: | --- |
| `body_bm25` | 0.4706 (8/17) | 0.5882 | 0.5294 | 0.5448 | Misses doc codes, title-only terms, and colloquial aliases |
| `metadata_only` | 0.7647 (13/17) | 0.8824 | 0.8235 | 0.8389 | Ties across sibling docs sharing domain & entity tags |
| `plain_rrf` | 0.6471 (11/17) | 0.9412 | 0.7843 | 0.8249 | Recovers Top-5 recall, but unboosted body noise hurts Hit@1 |
| `three_stage_hybrid` | **0.9412 (16/17)** | **1.0000** | **0.9706** | **0.9783** | Alias normalization + code/title field boost + dynamic pruning + RRF + shingle rerank |

Includes an explicit failure counterexample (`q17_alias_overtrigger`): static alias expansion (`作废 → 撤回归档`) can over-trigger on mixed-intent queries and rank an archival rule above the target travel policy.

### B. Multimodal attribute & version counterexamples ([retrieval.py](retrieval.py) · [fixtures.json](fixtures.json))

| Case | Change | What to check |
| --- | --- | --- |
| `receipt` | Revise one guide, delete another, and restrict a third | Staff see only `guide@2` |
| `review` | Add the `finance` role and ask for review rules | The finance record becomes retrievable |
| `cap-closed` | Supply two visual attributes for an ambiguous text query | The correct record moves from 2nd to 1st |
| `long-stem` | Supply accurate attributes against a weak lexical match | Ranks 1st by attributes and 2nd after RRF |
| `wrong-attribute` | Supply a contradictory visual observation | Degrades a correct text Hit@1 down to 3rd |
| `missing-attribute` | Drop the visual channel | Lexical ordering survives intact |

**Scope.** These small synthetic suites verify access boundaries, revision monotonicity, rank fusion mechanics, and failure modes. Measuring production throughput or domain accuracy requires target hardware sizing and independently judged real user queries.
