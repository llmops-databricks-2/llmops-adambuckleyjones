"""The evaluation spec loads, and turns into MLflow records with IFAB text looked up, not stored."""

from pathlib import Path

import pytest
import yaml

from referee_ai.eval_dataset import build_records, ifab_keys, load_spec

SPEC = Path(__file__).resolve().parents[1] / "data" / "eval" / "referee_eval.yml"

IFAB_ROW = {"id": "a", "category": "single_law", "expected_behaviour": "answer", "review_status": "pending"}
AUTHORED_ROW = {
    "id": "b",
    "category": "out_of_scope",
    "expected_behaviour": "decline",
    "question": "Rugby?",
    "expected_response": "Decline.",
    "expected_laws": [],
    "review_status": "approved",
}
FAQS = {(12, 26): {"question": "IFAB wording?", "answer": "Corner kick.", "laws": [14, 12]}}


def write_spec(tmp_path: Path, rows: list[dict]) -> Path:
    """Write rows as a spec file and return its path."""
    path = tmp_path / "spec.yml"
    path.write_text(yaml.safe_dump({"rows": rows}))
    return path


def test_project_spec_is_valid() -> None:
    """The committed spec passes every check, with 28 rows."""
    rows = load_spec(SPEC)

    assert len(rows) == 28
    assert len(ifab_keys(rows)) == 17


def test_load_spec_lists_every_problem(tmp_path: Path) -> None:
    """Duplicate ids, unknown values and incomplete authored rows are all reported together."""
    rows = [
        {**AUTHORED_ROW, "category": "trivia"},
        {**AUTHORED_ROW, "expected_response": None},
        {**IFAB_ROW, "id": "b", "ifab": {"law_number": 1, "faq_number": 1}, "expected_response": "x"},
    ]

    with pytest.raises(ValueError) as error:
        load_spec(write_spec(tmp_path, rows))

    message = str(error.value)
    assert "duplicate id b" in message
    assert "unknown category 'trivia'" in message
    assert "authored rows need" in message
    assert "IFAB rows take the expected response" in message


def test_ifab_row_takes_answer_and_laws_from_the_faq() -> None:
    """A referee-voice question replaces IFAB's wording; the answer and the sorted Laws come from the FAQ."""
    row = {**IFAB_ROW, "ifab": {"law_number": 12, "faq_number": 26}, "question": "Keeper held it ten seconds?"}

    [record] = build_records([row], FAQS)

    assert record["inputs"] == {"question": "Keeper held it ten seconds?", "history": []}
    assert record["expectations"] == {
        "expected_response": "Corner kick.",
        "expected_behaviour": "answer",
        "expected_laws": [12, 14],
    }
    assert record["tags"]["source"] == "ifab_faq 12/26"


def test_ifab_row_without_a_question_keeps_ifab_wording() -> None:
    """With no question in the spec, the record asks IFAB's question."""
    [record] = build_records([{**IFAB_ROW, "ifab": {"law_number": 12, "faq_number": 26}}], FAQS)

    assert record["inputs"]["question"] == "IFAB wording?"


def test_authored_row_and_rejected_rows() -> None:
    """Authored rows keep their own text; rejected rows aren't built."""
    records = build_records([AUTHORED_ROW, {**AUTHORED_ROW, "id": "c", "review_status": "rejected"}], FAQS)

    assert [r["tags"]["eval_id"] for r in records] == ["b"]
    assert records[0]["expectations"]["expected_response"] == "Decline."
    assert records[0]["tags"]["source"] == "authored"


def test_missing_faq_fails() -> None:
    """A spec row pointing at a FAQ that isn't in the table fails instead of being skipped."""
    with pytest.raises(ValueError, match="no IFAB FAQ 1/99"):
        build_records([{**IFAB_ROW, "ifab": {"law_number": 1, "faq_number": 99}}], FAQS)
