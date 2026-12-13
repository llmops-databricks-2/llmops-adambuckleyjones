"""Turn the evaluation spec (data/eval/referee_eval.yml) into MLflow evaluation records.

IFAB rows only refer to a FAQ, so the caller passes the FAQs it looked up in the ifab_faqs table.
"""

from pathlib import Path
from typing import Any

import yaml

CATEGORIES = {
    "single_law",
    "multi_law",
    "law_change",
    "follow_up",
    "needs_detail",
    "structured",
    "out_of_scope",
    "regression",
}
BEHAVIOURS = {"answer", "clarify", "genie", "decline"}
REVIEW_STATUSES = {"pending", "approved", "edited", "rejected"}


def load_spec(path: str | Path) -> list[dict[str, Any]]:
    """Load and check the spec's rows. Raises ValueError listing every problem found."""
    rows = yaml.safe_load(Path(path).read_text())["rows"]
    problems = []
    ids = [row.get("id") for row in rows]
    problems += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for row in rows:
        rid = row.get("id")
        if row.get("category") not in CATEGORIES:
            problems.append(f"{rid}: unknown category {row.get('category')!r}")
        if row.get("expected_behaviour") not in BEHAVIOURS:
            problems.append(f"{rid}: unknown expected_behaviour {row.get('expected_behaviour')!r}")
        if row.get("review_status") not in REVIEW_STATUSES:
            problems.append(f"{rid}: unknown review_status {row.get('review_status')!r}")
        if "ifab" in row:
            if "expected_response" in row:
                problems.append(f"{rid}: IFAB rows take the expected response from the FAQ")
        elif not row.get("question") or not row.get("expected_response") or "expected_laws" not in row:
            problems.append(f"{rid}: authored rows need question, expected_response and expected_laws")
    if problems:
        raise ValueError("; ".join(problems))
    return rows


def ifab_keys(rows: list[dict[str, Any]]) -> set[tuple[int, int]]:
    """Return the (law_number, faq_number) of every IFAB row, to look up in ifab_faqs."""
    return {(row["ifab"]["law_number"], row["ifab"]["faq_number"]) for row in rows if "ifab" in row}


def build_records(rows: list[dict[str, Any]], faqs: dict[tuple[int, int], dict[str, Any]]) -> list[dict[str, Any]]:
    """Build one record per row that isn't rejected.

    faqs maps (law_number, faq_number) to the FAQ's question, answer and laws (every Law page that lists it).
    The record's inputs are the agent's arguments; its expectations are what the scorers check.
    """
    records = []
    for row in rows:
        if row["review_status"] == "rejected":
            continue
        if "ifab" in row:
            key = (row["ifab"]["law_number"], row["ifab"]["faq_number"])
            if key not in faqs:
                raise ValueError(f"{row['id']}: no IFAB FAQ {key[0]}/{key[1]} in ifab_faqs")
            faq = faqs[key]
            question = row.get("question", faq["question"])
            expected_response, expected_laws = faq["answer"], sorted(faq["laws"])
            source = f"ifab_faq {key[0]}/{key[1]}"
        else:
            question, expected_response = row["question"], row["expected_response"]
            expected_laws, source = row["expected_laws"], row.get("source", "authored")
        records.append(
            {
                "inputs": {"question": question, "history": row.get("history", [])},
                "expectations": {
                    "expected_response": expected_response,
                    "expected_behaviour": row["expected_behaviour"],
                    "expected_laws": expected_laws,
                },
                "tags": {
                    "eval_id": row["id"],
                    "category": row["category"],
                    "source": source,
                    "review_status": row["review_status"],
                },
            }
        )
    return records
