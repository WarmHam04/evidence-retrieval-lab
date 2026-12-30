# Evidence Retrieval Lab

[![Retrieval checks](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml/badge.svg)](https://github.com/WarmHam04/evidence-retrieval-lab/actions/workflows/test.yml)

## Enterprise document search

[Offline replay](enterprise/replay.html) · [中文演示与验收](enterprise/README.md) · [Spring service](enterprise/src/main/java/lab/Service.java) · [Access policy](enterprise/schema.sql) · [End-to-end tests](enterprise/smoke.py)

A Spring Boot API publishes versioned updates to RabbitMQ. PostgreSQL applies row-level visibility before keyword and vector ranking. Each result carries a document ID, revision, chunk number and two channel ranks. Run the disposable integration stack with Java 21, Maven, Docker Compose and Python 3.

```sh
sh enterprise/run.sh
```

The fixture vectors come from a local BGE-small-zh-v1.5 model. All inputs are synthetic. Unseen text uses keyword search only. The suite checks update ordering, tombstones, conflicting deliveries, role inheritance and access changes across revisions.

## Standalone Python reference

A small offline experiment in ranking Chinese evidence. It covers two questions. Can a search return an old or inaccessible document after an update? When does a visual cue help resolve text ambiguity, and when does it push the correct record down?

**Scope.** All documents, roles, features and labels are synthetic. Visual attributes are provided by hand. This project contains no client records, employer code or trained model. Its scores are regression checks on eight examples.

## Run in under a minute

Python 3.9+ with the standard library is sufficient.

```bash
git clone https://github.com/WarmHam04/evidence-retrieval-lab.git
cd evidence-retrieval-lab
python3 -m unittest -v
python3 retrieval.py
python3 retrieval.py | diff -u results.txt -
```

Read [the rankings](results.txt) alongside [the fixtures](fixtures.json). Each citation has a stable document key and a revision, e.g. `guide@2`.

## Two experiments

| Case | Change | What to check |
| --- | --- | --- |
| receipt | Revise one guide, delete another and restrict a third | Staff see only guide@2 |
| review | Add the finance role and ask for the review rules | The finance record becomes retrievable |
| cap-closed | Supply two attributes for an ambiguous observation | The correct record moves from second to first |
| long-stem | Give the correct attributes but a weak lexical rank | The correct record ranks first by attributes and second after fusion |
| wrong-attribute | Supply a contradictory visual observation | The correct text result falls from first to third |
| missing-attribute | Drop the visual channel | The lexical ordering survives |

## Reproduce or extend

1. Append document events as `[key, revision, role, body, attributes]`. Each key has a monotonic revision. A null body is a tombstone. The highest revision wins even after late delivery.
2. Add queries as `[case, roles, text, attributes, relevant_keys]`. Only the evaluator reads relevant keys. Role membership is supplied by the local test harness. A deployed service would need an authenticated identity provider.
3. Run [retrieval.py](retrieval.py). Filter by role before scoring. Rank Chinese bigrams with BM25 and attribute sets by Jaccard similarity. Drop zero scores and sum reciprocal ranks with constant 60. Document keys break ties.
4. Inspect Hit@1, Recall@5, reciprocal rank and binary nDCG@5 per query. For new fixtures, review the differences before committing an updated snapshot.

The small candidate pools make Recall@5 easy to saturate. Use the ordering and the counterexamples to debug behavior. Evaluating a visual encoder would require image-derived features, independently judged relevance and held-out scenes.
