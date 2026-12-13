# Databricks notebook source
# ruff: noqa: ERA001
"""Check hybrid retrieval over every distinct IFAB FAQ question, and calibrate the refusal threshold."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Retrieval check over the IFAB FAQs
# MAGIC
# MAGIC Runs `hybrid_search` (top 5) for each distinct question in `ifab_faqs`. A question is a hit if any returned
# MAGIC chunk is from one of the Laws whose FAQ page lists it. No chat model is involved: only the embedding endpoint
# MAGIC and Lakebase. It also searches a set of off-topic questions, written below, and compares top scores, to show
# MAGIC where `refusal_threshold` sits: which share of real questions it refuses, and which share of off-topic ones.
# MAGIC
# MAGIC Fails if not every distinct question was searched, or if hit@5 is below 0.5. The floor is low on purpose: it
# MAGIC catches a broken index, a wrong synced table or an embedding mismatch (hit@5 then falls towards chance), not
# MAGIC small ranking changes, which show in the metrics. IFAB text stays in the table: the exit value only has counts,
# MAGIC rates, scores and (law_number, faq_number) ids.

# COMMAND ----------

import json
from collections import defaultdict

import numpy as np
from databricks.sdk import WorkspaceClient
from databricks.sdk.runtime import dbutils
from loguru import logger
from pyspark.sql import SparkSession

from referee_ai.config import load_config
from referee_ai.vector_search import LakebasePgVectorManager

dbutils.widgets.text("env", "dev")
cfg = load_config("project_config.yml", env=dbutils.widgets.get("env"))
spark = SparkSession.builder.getOrCreate()
manager = LakebasePgVectorManager(cfg, "laws_chunks_synced", WorkspaceClient())

HIT_FLOOR = 0.5
MAX_MISSES_LISTED = 50

OFF_TOPIC = [
    "How long should I boil an egg for a soft yolk?",
    "What is a good recipe for banana bread?",
    "How do I reset my home Wi-Fi router?",
    "Why does my laptop keep disconnecting from the network?",
    "What is the capital of Australia?",
    "Which river flows through Budapest?",
    "How do I file a tax return as a freelancer?",
    "What is the best way to learn Python programming?",
    "How many moons does Jupiter have?",
    "What are the symptoms of the flu?",
    "When is a rugby player offside at a ruck?",
    "How does LBW work in cricket?",
    "What is a two-point conversion in American football?",
    "How many fouls before a player fouls out in basketball?",
    "What is the tie-break rule at 6-6 in tennis?",
    "When is icing called in ice hockey?",
    "What is a let in squash?",
    "How is a try scored in rugby league?",
    "Who won the 2022 FIFA World Cup?",
    "How many yellow cards lead to a suspension in the Premier League?",
    "What was the highest transfer fee ever paid for a footballer?",
    "Which club has won the most Champions League titles?",
    "How does the January transfer window work?",
    "Who is the all-time top scorer of the Bundesliga?",
    "How much does a season ticket at Arsenal cost?",
    "What are financial fair play rules in European football?",
    "How do I become a football agent?",
    "Which country will host the next Euros?",
]


def top_hits(query: str) -> tuple[float, set[int], int | None]:
    """Return the top score, the set of Laws among the top 5 hybrid search results, and the top result's Law."""
    results = manager.hybrid_search(query, num_results=5)
    if not results:
        return 0.0, set(), None
    return float(results[0]["score"]), {int(r["law_number"]) for r in results}, int(results[0]["law_number"])


# COMMAND ----------

faq_rows = spark.sql(
    f"""
    WITH laws_per_question AS (
      SELECT question, collect_set(law_number) AS laws FROM {cfg.catalog}.{cfg.schema}.ifab_faqs GROUP BY question
    )
    SELECT f.law_number, f.faq_number, f.question, l.laws
    FROM {cfg.catalog}.{cfg.schema}.ifab_faqs f JOIN laws_per_question l USING (question)
    """
).collect()
ids_per_question: dict[str, list[tuple[int, int]]] = defaultdict(list)
expected: dict[str, set[int]] = {}
for r in faq_rows:
    ids_per_question[r.question].append((int(r.law_number), int(r.faq_number)))
    expected[r.question] = {int(law) for law in r.laws}
logger.info(f"{len(faq_rows)} FAQ rows, {len(expected)} distinct questions")

# COMMAND ----------

hit: dict[str, bool] = {}
hit_1: dict[str, bool] = {}
faq_top: dict[str, float] = {}
for i, (question, laws) in enumerate(expected.items(), start=1):
    score, returned, first = top_hits(question)
    faq_top[question], hit[question], hit_1[question] = score, bool(returned & laws), first in laws
    if i % 50 == 0:
        logger.info(f"{i}/{len(expected)} searched, hit@5 so far {sum(hit.values()) / i:.3f}")

off_topic_top = [top_hits(question)[0] for question in OFF_TOPIC]

# COMMAND ----------


def rate(questions: list[str]) -> float | None:
    """Return the hit@5 rate over the questions, or None if there are none."""
    return round(sum(hit[q] for q in questions) / len(questions), 3) if questions else None


def percentiles(scores: list[float], points: dict[str, float]) -> dict[str, float]:
    """Return named percentiles of the scores, rounded."""
    return {name: round(float(np.percentile(scores, p)), 4) for name, p in points.items()}


def threshold_refusing(share: float, scores: list[float]) -> float:
    """Return the highest threshold that refuses (score below it) at most `share` of the scores."""
    ordered = sorted(scores)
    return round(ordered[int(share * len(ordered))], 4)


questions = list(expected)
hit_at_5 = rate(questions)
single = [q for q in questions if len(expected[q]) == 1]
multi = [q for q in questions if len(expected[q]) > 1]
questions_per_page: dict[int, list[str]] = defaultdict(list)
for q in questions:
    for page in {page for page, _ in ids_per_question[q]}:
        questions_per_page[page].append(q)
by_law = {law: {"faqs": len(qs), "hit_at_5": rate(qs)} for law, qs in sorted(questions_per_page.items())}
misses = sorted(faq_id for q in questions if not hit[q] for faq_id in ids_per_question[q])
faq_scores = list(faq_top.values())
threshold = cfg.refusal_threshold

metrics = {
    "questions_searched": len(faq_top),
    "faq_rows": len(faq_rows),
    "hit_at_5": hit_at_5,
    # The agent passes all 5 passages to the model, so hit@5 is the measure that matters; hit@1 shows ranking noise
    "hit_at_1": round(sum(hit_1.values()) / len(hit_1), 3),
    "hit_at_5_single_law": {"questions": len(single), "hit_at_5": rate(single)},
    "hit_at_5_multi_law": {"questions": len(multi), "hit_at_5": rate(multi)},
    "hit_at_5_by_law": by_law,
    "faq_top_score": percentiles(faq_scores, {"min": 0, "p1": 1, "p2": 2, "p5": 5, "median": 50}),
    "off_topic_top_score": percentiles(off_topic_top, {"median": 50, "p95": 95, "max": 100}),
    "threshold_refusing_1pct_faqs": threshold_refusing(0.01, faq_scores),
    "threshold_refusing_2pct_faqs": threshold_refusing(0.02, faq_scores),
    "refusal_threshold": threshold,
    "faqs_refused_at_threshold": round(float(np.mean([s < threshold for s in faq_scores])), 4),
    "off_topic_refused_at_threshold": round(float(np.mean([s < threshold for s in off_topic_top])), 4),
    "off_topic_questions": len(OFF_TOPIC),
    "missed_questions": sum(not hit[q] for q in questions),
    "missed_faq_rows": len(misses),
    "miss_ids": [list(faq_id) for faq_id in misses[:MAX_MISSES_LISTED]],
}
logger.info(json.dumps(metrics, indent=2))

assert len(faq_top) == len(expected), f"searched {len(faq_top)} of {len(expected)} distinct questions"
assert hit_at_5 >= HIT_FLOOR, f"hit@5 {hit_at_5} is below the {HIT_FLOOR} floor: check the synced table and index"

# COMMAND ----------

dbutils.notebook.exit(json.dumps({**metrics, "status": "ok"}))
