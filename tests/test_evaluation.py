"""The code checks score the agent's outputs against each row's expectations."""

from referee_ai.evaluation import behaviour_check, cites_expected_law

ANSWER = {"answer": "Sending-off and a penalty kick (Law 12.4, p124).", "refused": False, "tools_called": []}


def test_behaviour_check_for_each_kind_of_row() -> None:
    """Answers must not be refused, declines must be, and Genie rows must call a Genie tool."""
    assert behaviour_check(outputs=ANSWER, expectations={"expected_behaviour": "answer"})
    assert not behaviour_check(outputs={**ANSWER, "refused": True}, expectations={"expected_behaviour": "answer"})
    assert behaviour_check(outputs={**ANSWER, "refused": True}, expectations={"expected_behaviour": "decline"})
    assert behaviour_check(
        outputs={**ANSWER, "answer": "The Laws of the Game don't cover this."},
        expectations={"expected_behaviour": "decline"},
    )
    assert not behaviour_check(outputs=ANSWER, expectations={"expected_behaviour": "genie"})
    assert behaviour_check(
        outputs={**ANSWER, "tools_called": ["query_space_01f1"]}, expectations={"expected_behaviour": "genie"}
    )


def test_cites_expected_law() -> None:
    """A citation of any expected Law passes; Law 1 doesn't match Law 12; rows without Laws pass."""
    assert cites_expected_law(outputs=ANSWER, expectations={"expected_laws": [12, 14]})
    assert not cites_expected_law(outputs=ANSWER, expectations={"expected_laws": [1]})
    assert cites_expected_law(outputs=ANSWER, expectations={"expected_laws": []})
    assert cites_expected_law(outputs=ANSWER, expectations={"expected_laws": [12.0]}), "the dataset stores floats"
