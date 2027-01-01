"""Measure synthetic RabbitMQ prefetch=1 + 50-chunk JDBC batch ingestion throughput and version ordering."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import statistics
import time
from smoke import call, query, submit

ROOT = Path(__file__).resolve().parent


def await_outcome(receipt):
    t0 = time.perf_counter()
    for _ in range(300):
        outcome = call("receipts/" + receipt)["outcome"]
        if outcome != "pending":
            return outcome, (time.perf_counter() - t0) * 1000.0
        time.sleep(0.02)
    raise TimeoutError(f"Timed out waiting for receipt {receipt}")


def run_stress(doc_count=60, chunks_per_doc=10):
    # 60 synthetic documents x 10 chunks = 600 chunks (12 JDBC batches of 50),
    # followed by 15 late stale v1 deliveries after v2 updates to verify monotonic revision fencing.
    primary_events = []
    for i in range(doc_count):
        key = f"sop_{i:03d}"
        audience = ("staff", "th_county", "gz_city", "gd_prov", "finance", "lab")[i % 6]
        rev = 2 if i < 15 else 1
        body = "\n".join(f"{key} 第{rev}版 第{c}条 合成业务规范切片" for c in range(1, chunks_per_doc + 1))
        primary_events.append(([key, rev, audience, f"合成制度_{i:03d}", body], "indexed"))

    stale_events = []
    for i in range(15):
        key = f"sop_{i:03d}"
        audience = ("staff", "th_county", "gz_city", "gd_prov", "finance", "lab")[i % 6]
        stale_body = "\n".join(f"{key} 旧版作废条目_{c}" for c in range(1, chunks_per_doc + 1))
        stale_events.append(([key, 1, audience, f"旧版制度_{i:03d}", stale_body], "stale"))

    t_start = time.perf_counter()
    receipts = []
    with ThreadPoolExecutor(8) as pool:
        batch1 = [(pool.submit(submit, ev), expected) for ev, expected in primary_events]
        receipts.extend((fut.result(), expected) for fut, expected in batch1)
        batch2 = [(pool.submit(submit, ev), expected) for ev, expected in stale_events]
        receipts.extend((fut.result(), expected) for fut, expected in batch2)

    waits = []
    for receipt, expected in receipts:
        actual, ms = await_outcome(receipt)
        assert actual == expected, (receipt, expected, actual)
        waits.append(ms)
    elapsed_sec = time.perf_counter() - t_start

    # Verify stale v1 content never resurrected any updated v2 document.
    for role in ("prov", "city-auditor", "lab"):
        hits = query(role, "旧版作废条目")
        assert not hits, f"Stale revision leaked for {role}: {hits}"

    total_chunks = doc_count * chunks_per_doc
    summary = {
        "synthetic_documents_indexed": doc_count,
        "stale_deliveries_rejected": 15,
        "chunks_per_document": chunks_per_doc,
        "total_chunks_written": total_chunks,
        "jdbc_batch_size": 50,
        "rabbitmq_prefetch": 1,
        "elapsed_seconds": round(elapsed_sec, 3),
        "documents_per_minute": round(doc_count / elapsed_sec * 60.0, 1),
        "chunks_per_second": round(total_chunks / elapsed_sec, 1),
        "receipt_poll_p50_ms": round(statistics.median(waits), 2),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
        },
    }
    (ROOT / "target").mkdir(exist_ok=True)
    (ROOT / "target" / "stress.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print("PASS stress:", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    run_stress()
