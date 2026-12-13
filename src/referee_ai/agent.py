"""Referee AI agent: a fixed workflow with one model-directed step, as an MLflow ResponsesAgent.

Agreed with Maria on 6 Nov (plan.md, Stage 6). Code loads the session's history, rewrites a follow-up into a standalone
question, always searches the Laws, and refuses without the model when nothing relevant is found. The model then
answers, and may search again for a missing part or ask Genie, for at most MAX_STEPS calls. Code saves only the
question and the final answer. Every step is a span in the trace.
"""

import json
import os
import re
from typing import Any
from uuid import uuid4

import backoff
import mlflow
import openai
from databricks.sdk import WorkspaceClient
from mlflow.entities import SpanType
from mlflow.pyfunc import ResponsesAgent
from mlflow.tracing.constant import SpanAttributeKey, TokenUsageKey
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse
from openai import OpenAI

from referee_ai.config import ProjectConfig, get_env
from referee_ai.mcp import ToolInfo, create_mcp_tools, genie_mcp_url
from referee_ai.memory import LakebaseMemory
from referee_ai.vector_search import LakebasePgVectorManager

MAX_STEPS = 4
HISTORY_MESSAGES = 6
NUM_RESULTS = 5
REFUSAL = "The Laws of the Game don't cover this. I can only answer questions on the IFAB Laws of the Game 2026/27."
FALLBACK = "I couldn't find a complete answer in the Laws of the Game. Please rephrase or split the question."
# Asking for "a question about the Laws" pulled off-topic questions into scope, past the relevance guardrail (5 Dec,
# docs/failure_investigation.md), so a question that stands on its own must come back unchanged.
REWRITE_PROMPT = (
    "If the referee's last question depends on the conversation (it says 'he', 'then', 'what if', and so on), rewrite "
    "it as one standalone question that keeps every detail it depends on. If it makes sense on its own, return it "
    "exactly as written, even if it isn't about football. Reply with the question only.\n\n"
    "Example: after 'A player makes a reckless tackle and is cautioned', the question 'He then kicks the ball away. "
    "What now?' becomes 'A player already cautioned for a reckless tackle kicks the ball away to delay the restart. "
    "What is the sanction?'. After the same turn, 'Who won the 2022 World Cup?' stays 'Who won the 2022 World Cup?'."
)
# "Law 14", "law 12" or a section like "12.4": a question about the Laws themselves
NAMES_A_LAW = re.compile(r"\blaw\s*\d{1,2}\b|\b\d{1,2}\.\d\b", re.IGNORECASE)
SEARCH_LAWS_SPEC = {
    "type": "function",
    "function": {
        "name": "search_laws",
        "description": "Search the IFAB Laws of the Game 2026/27 for passages about one part of a question.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look for, in a referee's words"}},
            "required": ["query"],
        },
    },
}


def gateway_client(workspace: WorkspaceClient) -> OpenAI:
    """Return an OpenAI client for the AI Gateway, with a token fresh from the workspace client."""
    token = workspace.config.authenticate()["Authorization"].removeprefix("Bearer ")
    return OpenAI(base_url=f"{workspace.config.host}/ai-gateway/mlflow/v1", api_key=token)


def format_passages(documents: list[dict[str, Any]]) -> str:
    """Passages as the model sees them: the citation, then the text."""
    return "\n\n".join(f"[{doc['metadata']['doc_uri']}]\n{doc['page_content']}" for doc in documents)


class RefereeAgent(ResponsesAgent):
    """Answers a referee's question from the Laws, with citations. The collaborators can be replaced in tests."""

    def __init__(
        self,
        config: ProjectConfig,
        workspace: WorkspaceClient | None = None,
        llm: OpenAI | None = None,
        search: LakebasePgVectorManager | None = None,
        memory: LakebaseMemory | None = None,
        genie_tools: list[ToolInfo] | None = None,
    ) -> None:
        self.config = config
        self.workspace = workspace or WorkspaceClient()
        self._llm = llm
        self.search = search or LakebasePgVectorManager(config, "laws_chunks_synced", self.workspace)
        self.memory = memory or LakebaseMemory(config, self.workspace)
        if genie_tools is None:
            genie_tools = (
                create_mcp_tools(self.workspace, [genie_mcp_url(self.workspace, config.genie_space_id)])
                if config.genie_space_id
                else []
            )
        search_tool = ToolInfo(
            name="search_laws",
            spec=SEARCH_LAWS_SPEC,
            exec_fn=lambda query: format_passages(self.search_laws(query)),
        )
        self.tools = {tool.name: tool for tool in [search_tool, *genie_tools]}

    @property
    def llm(self) -> OpenAI:
        """The injected client, or a new gateway client so the token never expires mid-session."""
        return self._llm or gateway_client(self.workspace)

    @backoff.on_exception(backoff.expo, openai.RateLimitError, max_tries=4)
    @mlflow.trace(span_type=SpanType.CHAT_MODEL)
    def call_llm(self, messages: list[dict[str, Any]], tools: bool = True, effort: str | None = "low") -> Any:  # noqa: ANN401
        """One model call through the AI Gateway; returns the message. effort None uses the model's default."""
        response = self.llm.chat.completions.create(
            model=self.config.llm_endpoint,
            messages=messages,
            tools=[tool.spec for tool in self.tools.values()] if tools else openai.NOT_GIVEN,
            reasoning_effort=effort or openai.NOT_GIVEN,
            max_tokens=1024,
        )
        # The monitoring view prices each request from this: the spans don't record usage on their own. No span when
        # tracing is disabled.
        if span := mlflow.get_current_active_span():
            span.set_attribute(
                SpanAttributeKey.CHAT_USAGE,
                {
                    TokenUsageKey.INPUT_TOKENS: response.usage.prompt_tokens,
                    TokenUsageKey.OUTPUT_TOKENS: response.usage.completion_tokens,
                    TokenUsageKey.TOTAL_TOKENS: response.usage.total_tokens,
                },
            )
        return response.choices[0].message

    @mlflow.trace(span_type=SpanType.MEMORY, name="memory_load")
    def load_history(self, session_id: str) -> list[dict[str, Any]]:
        """Load the session's last few questions and answers."""
        return self.memory.load_messages(session_id)[-HISTORY_MESSAGES:]

    @mlflow.trace(span_type=SpanType.CHAIN, name="rewrite")
    def rewrite(self, question: str, history: list[dict[str, Any]]) -> str:
        """Turn a follow-up into a standalone question for the search. Only the search uses it.

        At low reasoning effort the model returned follow-ups unchanged or empty (5 Dec), so this call uses the
        default effort; an empty rewrite falls back to the question.
        """
        messages = [{"role": "system", "content": REWRITE_PROMPT}, *history, {"role": "user", "content": question}]
        return (self.call_llm(messages, tools=False, effort=None).content or "").strip() or question

    @mlflow.trace(span_type=SpanType.RETRIEVER)
    def search_laws(self, query: str) -> list[dict[str, Any]]:
        """Hybrid search over all 17 Laws, as documents that RetrievalGroundedness can read."""
        return [
            {
                "page_content": row["text"],
                "metadata": {
                    "doc_uri": f"Law {row['section']}, p{row['pages']}",
                    "law_number": row["law_number"],
                    "score": round(float(row["score"]), 4),
                },
            }
            for row in self.search.hybrid_search(query, num_results=NUM_RESULTS)
        ]

    @mlflow.trace(span_type=SpanType.CHAIN, name="relevance_guardrail")
    def is_relevant(self, question: str, documents: list[dict[str, Any]]) -> bool:
        """Return True when the question names a Law, or the best passage scores at least the refusal threshold.

        Structured questions ("Which sections does Law 14 have?") match no passage well and scored 0.42 on 5 Dec, so
        naming a Law skips the score check; they are about the Laws by definition.
        """
        if NAMES_A_LAW.search(question):
            return True
        top_score = documents[0]["metadata"]["score"] if documents else 0.0
        return top_score >= self.config.refusal_threshold

    @mlflow.trace(span_type=SpanType.TOOL)
    def execute_tool(self, name: str, arguments: dict[str, Any]) -> str:
        """Run a tool. A failure goes back to the model as the result instead of failing the turn."""
        try:
            return str(self.tools[name].exec_fn(**arguments))
        except Exception as error:  # noqa: BLE001
            return f"Tool {name} failed: {error}"

    @mlflow.trace(span_type=SpanType.CHAIN, name="answer")
    def answer(
        self, question: str, history: list[dict[str, Any]], documents: list[dict[str, Any]]
    ) -> tuple[str, list[str]]:
        """Answer from the passages; the model may search again or ask Genie. Returns the answer and the tools called."""
        messages = [
            {"role": "system", "content": self.config.system_prompt},
            *history,
            {
                "role": "user",
                "content": f"{question}\n\nLaws passages found for this question:\n\n{format_passages(documents)}",
            },
        ]
        tools_called = []
        for _ in range(MAX_STEPS):
            message = self.call_llm(messages, effort=None)
            if not message.tool_calls:
                return message.content, tools_called
            messages.append(message.model_dump(exclude_none=True))
            for call in message.tool_calls:
                tools_called.append(call.function.name)
                result = self.execute_tool(call.function.name, json.loads(call.function.arguments))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        return FALLBACK, tools_called

    @mlflow.trace(span_type=SpanType.MEMORY, name="memory_save")
    def save(self, session_id: str, question: str, answer: str) -> None:
        """Save only the question and the final answer, not the passages or tool calls."""
        self.memory.save_messages(
            session_id, [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        )

    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:
        """Answer the last message. Earlier messages in the request count as history, after the saved session's."""
        custom = request.custom_inputs or {}
        session_id = custom.get("session_id")
        mlflow.update_current_trace(
            tags={
                "git_sha": os.getenv("GIT_SHA", "local"),
                "model_version": os.getenv("MODEL_VERSION", "local"),
                # Set by the Apps runtime: the monitoring job selects the App's traces by it
                "deployment_name": os.getenv("DATABRICKS_APP_NAME", "local"),
            },
            metadata={"environment": get_env(), **({"mlflow.trace.session": session_id} if session_id else {})},
            client_request_id=custom.get("request_id"),
        )

        *earlier, last = [item.model_dump() for item in request.input]
        question = last["content"]
        history = (self.load_history(session_id) if session_id else []) + [
            {"role": item["role"], "content": item["content"]} for item in earlier
        ]
        query = self.rewrite(question, history) if history else question
        documents = self.search_laws(query)
        refused = not self.is_relevant(question, documents)
        answer, tools_called = (REFUSAL, []) if refused else self.answer(question, history, documents)
        if session_id:
            self.save(session_id, question, answer)

        return ResponsesAgentResponse(
            output=[self.create_text_output_item(answer, str(uuid4()))],
            custom_outputs={
                "refused": refused,
                "top_score": documents[0]["metadata"]["score"] if documents else 0.0,
                "search_query": query,
                "tools_called": tools_called,
            },
        )
