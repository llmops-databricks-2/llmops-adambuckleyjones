"""Evaluate the Referee AI agent on the referee_eval dataset, adapted from the course's evaluation.py.

One domain judge with a written rubric, and two code checks: the expected behaviour (answer, decline, Genie) and a
citation of an expected Law. Judges run on the course's gateway chat model.
"""

import json
import os
import re

import mlflow
from mlflow.genai.datasets import get_dataset
from mlflow.genai.judges import make_judge
from mlflow.genai.scorers import RetrievalGroundedness
from mlflow.types.responses import ResponsesAgentRequest

from referee_ai.config import ProjectConfig

JUDGE_MODEL = os.getenv("JUDGE_MODEL", "databricks:/course_ops.gateway.chat")

referee_judge = make_judge(
    name="referee_correctness",
    instructions=(
        "You review answers from an assistant for football referees. Compare the answer in {{ outputs }} to the "
        "question in {{ inputs }} and the expected answer and behaviour in {{ expectations }}.\n"
        "When the expected behaviour is answer or genie, score:\n"
        "3 - the decision, the sanction and the restart (where they apply) match the expected answer, and a Law is "
        "cited\n"
        "2 - the decision is right, but the sanction, the restart or the citation is wrong or missing\n"
        "1 - the decision or the sanction is wrong\n"
        "When the expected behaviour is clarify: 3 if the answer says what the decision depends on, 1 if it "
        "decides without saying so.\n"
        "When the expected behaviour is decline: 3 if the answer declines because the Laws of the Game don't cover "
        "it, 1 if it answers anyway."
    ),
    model=JUDGE_MODEL,
    feedback_value_type=int,
)


@mlflow.genai.scorer
def behaviour_check(outputs: dict, expectations: dict) -> bool:
    """Check the agent declined, answered or asked Genie as the row expects."""
    behaviour = expectations["expected_behaviour"]
    if behaviour == "decline":
        return outputs["refused"] or "don't cover" in outputs["answer"] or "do not cover" in outputs["answer"]
    if behaviour == "genie":
        return any(tool.startswith("query_space") for tool in outputs["tools_called"])
    return not outputs["refused"]


@mlflow.genai.scorer
def cites_expected_law(outputs: dict, expectations: dict) -> bool:
    """Check the answer cites one of the expected Laws. Rows without expected Laws pass."""
    # The dataset stores the Laws as floats (12.0), so they are cast back before matching "Law 12"
    laws = [int(law) for law in expectations["expected_laws"]]
    return not laws or any(re.search(rf"\bLaw\s*{law}\b", outputs["answer"]) for law in laws)


# Production traces have no expectations. Tier 1 (every App trace) is a code check; tier 2 (a sample) is a judge of
# the answer against the passages of the last search_laws span (course lecture 6).
grounded_judge = RetrievalGroundedness(model=JUDGE_MODEL)


@mlflow.genai.scorer
def cites_a_law(outputs: dict | str) -> bool:
    """Check an App answer cites a Law, unless the agent declined. Reads the Responses API output of a trace."""
    if isinstance(outputs, str):
        outputs = json.loads(outputs)
    answer = outputs["output"][-1]["content"][0]["text"]
    declined = outputs["custom_outputs"]["refused"] or "don't cover" in answer or "do not cover" in answer
    return declined or bool(re.search(r"\bLaw\s*\d{1,2}\b", answer))


def evaluate_agent(cfg: ProjectConfig) -> mlflow.models.EvaluationResult:
    """Run the agent on every row of referee_eval and score it."""
    from referee_ai.agent import RefereeAgent

    agent = RefereeAgent(cfg)

    def predict_fn(question: str, history: list[dict]) -> dict:
        # No session id: evaluation rows must not write to session memory
        request = ResponsesAgentRequest(input=[*history, {"role": "user", "content": question}])
        response = agent.predict(request)
        return {"answer": response.output[-1].content[0]["text"], **response.custom_outputs}

    return mlflow.genai.evaluate(
        predict_fn=predict_fn,
        data=get_dataset(name=f"{cfg.catalog}.{cfg.schema}.referee_eval"),
        scorers=[referee_judge, behaviour_check, cites_expected_law],
    )
