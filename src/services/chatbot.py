"""Answer support questions with documents from the configured Vector Store."""

import re

from openai import OpenAI
from openai.types.responses import Response, ResponseFileSearchToolCall

from src.services.vector_store import VectorStore

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.

• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

NO_SOURCE_REPLY = "I couldn't find an answer in the uploaded documents."
MAX_SOURCES = 3
ARTICLE_URL_PREFIX = "https://support.optisigns.com/hc/en-us/articles/"
SOURCE_LINE = re.compile(
    r"^[ \t]*(?:(?:[-*]|\d+\.)[ \t]+)?(?:\*\*)?Article URL(?:\*\*)?:(?:\*\*)?"
    r"[ \t]*(?:\n(?=[^\n]*https://))?[^\n]*",
    re.IGNORECASE | re.MULTILINE,
)
SOURCE_URL = re.compile(re.escape(ARTICLE_URL_PREFIX) + r'[^\s<>\[\]()"*]+')
FILE_CITATION_MARKER = re.compile(r"\ue200filecite\ue202[^\ue201]*\ue201")


class ChatbotError(RuntimeError):
    """The API could not produce a usable response."""


def ask_chatbot(client: OpenAI, model: str, store_id: str, question: str) -> str:
    """Require File Search for each question and show verified source URLs."""
    question = question.strip()
    if not question:
        raise ValueError("Question must not be empty")

    response = client.responses.create(
        model=model,
        instructions=SYSTEM_PROMPT,
        input=question,
        tools=[{"type": "file_search", "vector_store_ids": [store_id]}],
        tool_choice={"type": "file_search"},
        include=["file_search_call.results"],
        store=False,
    )
    if response.status != "completed":
        raise ChatbotError(f"OpenAI response did not complete (status: {response.status})")
    return _format_answer(response, VectorStore(client, store_id))


def _format_answer(response: Response, store: VectorStore) -> str:
    searches = [item for item in response.output if item.type == "file_search_call"]
    if not searches or any(search.status != "completed" for search in searches):
        raise ChatbotError("OpenAI File Search did not complete")

    raw_answer = FILE_CITATION_MARKER.sub("", response.output_text).strip()
    if not raw_answer:
        raise ChatbotError("OpenAI returned an empty answer")
    citation_ids = [
        annotation.file_id
        for item in response.output if item.type == "message"
        for content in item.content if content.type == "output_text"
        for annotation in content.annotations
        if annotation.type == "file_citation"
    ]
    reported_urls = [
        url.rstrip(".,;")
        for line in SOURCE_LINE.findall(raw_answer)
        for url in SOURCE_URL.findall(line)
    ]

    answer = SOURCE_LINE.sub("", raw_answer).strip()
    if not answer or not (citation_ids or reported_urls):
        return NO_SOURCE_REPLY

    sources = _verified_sources(store, searches, citation_ids, reported_urls)
    if not sources:
        return NO_SOURCE_REPLY

    source_lines = "\n".join(f"Article URL: {url}" for url in sources)
    return f"{answer}\n\n{source_lines}"


def _verified_sources(
    store: VectorStore,
    searches: list[ResponseFileSearchToolCall],
    citation_ids: list[str],
    reported_urls: list[str],
) -> list[str]:
    """Match citations to indexed files and check URLs against retrieved results."""
    urls_by_file = {}
    retrieved_ids = set()
    for search in searches:
        for result in search.results or []:
            if not result.file_id:
                continue
            retrieved_ids.add(result.file_id)
            url = (result.attributes or {}).get("article_url")
            if isinstance(url, str) and url.startswith(ARTICLE_URL_PREFIX):
                urls_by_file[result.file_id] = url

    possible_sources = set(citation_ids)
    if reported_urls:
        possible_sources.update(retrieved_ids)
    missing = possible_sources - urls_by_file.keys()
    if missing:
        # File Search may return file IDs without the attached attributes.
        for _, file in store.iter_managed_files():
            if file.id not in missing or file.status != "completed":
                continue
            url = (file.attributes or {}).get("article_url")
            if isinstance(url, str) and url.startswith(ARTICLE_URL_PREFIX):
                urls_by_file[file.id] = url

    cited_urls = [urls_by_file[file_id] for file_id in citation_ids if file_id in urls_by_file]
    retrieved_urls = {urls_by_file[file_id] for file_id in retrieved_ids if file_id in urls_by_file}
    cited_urls.extend(url for url in reported_urls if url in retrieved_urls)
    return list(dict.fromkeys(cited_urls))[:MAX_SOURCES]
