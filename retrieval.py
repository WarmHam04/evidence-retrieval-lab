"""Offline retrieval over versioned documents. All bundled examples are synthetic."""
from collections import Counter
from dataclasses import dataclass
from math import log, log2
from pathlib import Path
import json
import re


@dataclass(frozen=True)
class Document:
    key: str
    revision: int
    role: str
    body: str
    attributes: tuple


def tokenize(text):
    for word in re.findall(r"[一-鿿]+|[a-z0-9]+", text.lower()):
        if word.isascii() or len(word) == 1:
            yield word
        else:
            yield from (word[i:i + 2] for i in range(len(word) - 1))


def bm25(docs, query):
    terms = {d.key: Counter(tokenize(d.body)) for d in docs}
    lengths = {key: sum(counter.values()) for key, counter in terms.items()}
    mean = sum(lengths.values()) / max(1, len(docs)) or 1
    result = Counter()
    for token in sorted(set(tokenize(query))):
        df = sum(token in counter for counter in terms.values())
        idf = log(1 + (len(docs) - df + .5) / (df + .5))
        for key, counter in terms.items():
            tf = counter[token]
            if tf:
                norm = 1.2 * (.25 + .75 * lengths[key] / mean)
                result[key] += idf * tf * 2.2 / (tf + norm)
    return result


def ranked(scores):
    return sorted((k for k, v in scores.items() if v > 0), key=lambda k: (-scores[k], k))


def fuse(*channels):
    scores = Counter()
    for channel in channels:
        for rank, key in enumerate(channel, 1):
            scores[key] += 1 / (60 + rank)
    return ranked(scores)


class Index:
    def __init__(self, events):
        self.latest = {}
        for key, rev, role, text, attrs in events:
            doc = Document(key, rev, role, text, tuple(attrs))
            previous = self.latest.get(key)
            if previous and previous.revision == rev and previous != doc:
                raise ValueError(f"conflicting revision {key}@{rev}")
            if not previous or previous.revision < rev:
                self.latest[key] = doc

    def search(self, roles, text, attrs):
        # Filter before computing corpus statistics or attribute scores.
        visible = [d for d in self.latest.values() if d.body and d.role in set(roles)]
        lexical = ranked(bm25(visible, text))
        features = set(attrs)
        visual = ranked({d.key: len(features.intersection(d.attributes)) /
                         max(1, len(features.union(d.attributes))) for d in visible})
        return {"bm25": lexical, "attributes": visual, "rrf": fuse(lexical, visual)}


def metrics(order, gold, k=5):
    relevant = set(gold)
    if not relevant or len(order) != len(set(order)):
        raise ValueError("expected labeled queries and unique document IDs")
    hits = [i for i, key in enumerate(order, 1) if key in relevant]
    top = [i for i in hits if i <= k]
    ideal = sum(1 / log2(i + 1) for i in range(1, min(k, len(relevant)) + 1))
    return {"hit1": int(1 in hits), "recall": len(top) / len(relevant),
            "rr": 1 / hits[0] if hits else 0,
            "ndcg": sum(1 / log2(i + 1) for i in top) / ideal}


def evaluate(fixtures):
    index = Index(fixtures["documents"])
    for name, roles, text, attrs, gold in fixtures["queries"]:
        for mode, order in index.search(roles, text, attrs).items():
            citations = [f"{key}@{index.latest[key].revision}" for key in order]
            yield {"case": name, "mode": mode, "ranking": citations, **metrics(order, gold)}


if __name__ == "__main__":
    data = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf8"))
    rows = list(evaluate(data))
    print("case                method      Hit@1 R@5   RR    nDCG@5  citations")
    for r in rows:
        print("{case:19} {mode:11} {hit1}     {recall:.2f}  {rr:.2f}  {ndcg:.2f}    ".format(**r)
              + (", ".join(r["ranking"]) or "-"))
