"""The agent's fixed workflow: what always runs, what only runs sometimes, and what is saved."""

import json
from pathlib import Path
from types import SimpleNamespace

import mlflow
import openai
import pytest
from mlflow.types.responses import ResponsesAgentRequest

from referee_ai.agent import FALLBACK, MAX_STEPS, REFUSAL, RefereeAgent
from referee_ai.config import ProjectConfig

CONFIG = ProjectConfig.from_yaml(str(Path(__file__).resolve().parents[1] / "project_config.yml"), "dev")


def message(content: str | None = None, tool: tuple[str, dict] | None = None) -> SimpleNamespace:
    """Build a model message: text, or one tool call."""
    calls = None
    if tool:
        function = SimpleNamespace(name=tool[0], arguments=json.dumps(tool[1]))
        calls = [SimpleNamespace(id="call-1", function=function)]
    return SimpleNamespace(
        content=content,
        tool_calls=calls,
        model_dump=lambda **_: {"role": "assistant", "content": content, "tool_calls": "..."},
    )


class FakeLLM:
    """Returns scripted messages in order (repeating the last) and records each request."""

    def __init__(self, *replies: SimpleNamespace) -> None:
        self.replies, self.requests = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request: object) -> SimpleNamespace:
        """Record the request and return the next reply."""
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120)
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)], usage=usage)


class FakeSearch:
    """Returns one chunk with a fixed score and records each query."""

    def __init__(self, score: float) -> None:
        self.score, self.queries = score, []

    def hybrid_search(self, query: str, num_results: int) -> list[dict]:
        """Record the query and return one chunk."""
        self.queries.append(query)
        return [
            {
                "text": "12.4 Sending-off offences ...",
                "section": "12.4",
                "pages": "123",
                "law_number": 12,
                "score": self.score,
            }
        ]


class FakeMemory:
    """Holds sessions in a dict."""

    def __init__(self, saved: list[dict] | None = None) -> None:
        self.sessions = {"s1": saved or []}

    def load_messages(self, session_id: str) -> list[dict]:
        """Return the session's messages."""
        return list(self.sessions.get(session_id, []))

    def save_messages(self, session_id: str, messages: list[dict]) -> None:
        """Append to the session."""
        self.sessions.setdefault(session_id, []).extend(messages)


@pytest.fixture(autouse=True)
def no_tracing() -> None:
    """Turn tracing off: tests don't write traces."""
    mlflow.tracing.disable()


def agent(llm: FakeLLM, score: float = 0.6, memory: FakeMemory | None = None) -> RefereeAgent:
    """Build an agent with fakes and no Genie tools."""
    return RefereeAgent(
        CONFIG, workspace=object(), llm=llm, search=FakeSearch(score), memory=memory or FakeMemory(), genie_tools=[]
    )


def ask(referee: RefereeAgent, question: str, session_id: str = "s1") -> SimpleNamespace:
    """Ask one question in a session and return the answer text and custom outputs."""
    request = ResponsesAgentRequest(
        input=[{"role": "user", "content": question}], custom_inputs={"session_id": session_id}
    )
    response = referee.predict(request)
    return SimpleNamespace(text=response.output[0].content[0]["text"], custom=response.custom_outputs)


def test_new_question_searches_once_without_a_rewrite() -> None:
    """With no history, the question goes straight to the search and the model is called once."""
    llm = FakeLLM(message("Sending-off (Law 12.4, p123)."))
    referee = agent(llm)

    answer = ask(referee, "Second caution?")

    assert answer.text == "Sending-off (Law 12.4, p123)."
    assert referee.search.queries == ["Second caution?"]
    assert len(llm.requests) == 1


def test_follow_up_is_rewritten_for_the_search_only() -> None:
    """With history, the search gets the rewrite; the model answers the referee's own question."""
    history = [{"role": "user", "content": "Reckless tackle?"}, {"role": "assistant", "content": "Caution."}]
    llm = FakeLLM(message("Already cautioned player kicks the ball away?"), message("Sending-off."))
    referee = agent(llm, memory=FakeMemory(history))

    ask(referee, "He then kicks the ball away?")

    assert referee.search.queries == ["Already cautioned player kicks the ball away?"]
    assert llm.requests[0]["tools"] is openai.NOT_GIVEN
    assert llm.requests[1]["messages"][-1]["content"].startswith("He then kicks the ball away?")


def test_refuses_below_the_threshold_without_calling_the_model() -> None:
    """A top score under the threshold returns the fixed refusal and never calls the model."""
    llm = FakeLLM(message("should not be used"))
    referee = agent(llm, score=CONFIG.refusal_threshold - 0.01)

    answer = ask(referee, "Who won the 2022 World Cup?")

    assert answer.text == REFUSAL
    assert answer.custom["refused"] is True
    assert llm.requests == []


def test_model_can_search_again_then_answer() -> None:
    """A search_laws call runs the search again and its result goes back to the model."""
    llm = FakeLLM(message(tool=("search_laws", {"query": "restart"})), message("Indirect free kick."))
    referee = agent(llm)

    answer = ask(referee, "Decision and restart?")

    assert answer.text == "Indirect free kick."
    assert referee.search.queries == ["Decision and restart?", "restart"]
    assert answer.custom["tools_called"] == ["search_laws"]
    assert llm.requests[1]["messages"][-1]["role"] == "tool"


def test_tool_loop_stops_at_the_cap() -> None:
    """A model that keeps calling tools gets the fallback answer after MAX_STEPS calls."""
    llm = FakeLLM(message(tool=("search_laws", {"query": "again"})))
    referee = agent(llm)

    answer = ask(referee, "Endless?")

    assert answer.text == FALLBACK
    assert len(llm.requests) == MAX_STEPS


def test_only_the_question_and_answer_are_saved() -> None:
    """Passages and tool calls stay out of memory."""
    llm = FakeLLM(message(tool=("search_laws", {"query": "x"})), message("Penalty kick."))
    memory = FakeMemory()
    referee = agent(llm, memory=memory)

    ask(referee, "Handball on the line?", session_id="s2")

    assert memory.sessions["s2"] == [
        {"role": "user", "content": "Handball on the line?"},
        {"role": "assistant", "content": "Penalty kick."},
    ]


@pytest.mark.parametrize("question", ["Which sections does Law 14 have?", "What does 12.4 say about DOGSO?"])
def test_question_naming_a_law_skips_the_score_check(question: str) -> None:
    """A question about the Laws themselves reaches the model even when no passage scores well."""
    llm = FakeLLM(message("Law 14 has four sections."))
    referee = agent(llm, score=CONFIG.refusal_threshold - 0.05)

    answer = ask(referee, question)

    assert answer.custom["refused"] is False
    assert len(llm.requests) == 1


def test_empty_rewrite_falls_back_to_the_question() -> None:
    """If the rewrite comes back empty, the search uses the referee's question instead of an empty string."""
    history = [{"role": "user", "content": "Reckless tackle?"}, {"role": "assistant", "content": "Caution."}]
    referee = agent(FakeLLM(message(""), message("Sending-off.")), memory=FakeMemory(history))

    ask(referee, "He then kicks the ball away?")

    assert referee.search.queries == ["He then kicks the ball away?"]
