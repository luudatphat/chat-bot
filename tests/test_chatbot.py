from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import main
from src.services.chatbot import NO_SOURCE_REPLY, SYSTEM_PROMPT, ChatbotError, ask_chatbot

QUESTION = "How do I add a YouTube video?"
MODEL = "gpt-6-luna"
STORE_ID = "vs_test"
YOUTUBE_URL = (
    "https://support.optisigns.com/hc/en-us/articles/"
    "360051014713-How-to-Use-YouTube-with-OptiSigns"
)


@pytest.fixture
def client():
    return MagicMock()


def response(text, file_urls=None, citation_ids=(), search_status="completed"):
    results = [
        SimpleNamespace(file_id=file_id, attributes={"article_url": url} if url else None)
        for file_id, url in (file_urls or {}).items()
    ]
    search = SimpleNamespace(type="file_search_call", status=search_status, results=results)
    annotations = [
        SimpleNamespace(type="file_citation", file_id=file_id) for file_id in citation_ids
    ]
    content = SimpleNamespace(type="output_text", annotations=annotations)
    message = SimpleNamespace(type="message", content=[content])
    return SimpleNamespace(status="completed", output=[search, message], output_text=text)


def test_ask_uses_only_file_search_and_prints_the_cited_article(client):
    client.responses.create.return_value = response(
        "Open Files/Assets and select YouTube.\ue200filecite\ue202turn0file1\ue201",
        file_urls={"file-youtube": YOUTUBE_URL},
        citation_ids=["file-youtube", "file-youtube"],
    )

    answer = ask_chatbot(client, MODEL, STORE_ID, QUESTION)

    client.responses.create.assert_called_once_with(
        model=MODEL,
        instructions=SYSTEM_PROMPT,
        input=QUESTION,
        tools=[{"type": "file_search", "vector_store_ids": [STORE_ID]}],
        tool_choice={"type": "file_search"},
        include=["file_search_call.results"],
        store=False,
    )
    assert answer == f"Open Files/Assets and select YouTube.\n\nArticle URL: {YOUTUBE_URL}"


def test_ask_validates_explicit_article_urls_against_search_results(client):
    client.responses.create.return_value = response(
        f"Paste the video URL.\n\nArticle URL:\n{YOUTUBE_URL}\n"
        "Article URL: https://example.com/unrelated",
        file_urls={"file-youtube": YOUTUBE_URL},
    )

    assert ask_chatbot(client, MODEL, STORE_ID, QUESTION) == (
        f"Paste the video URL.\n\nArticle URL: {YOUTUBE_URL}"
    )


@pytest.mark.parametrize(
    ("file_urls", "citation_ids", "source_line"),
    [
        ({"file-youtube": None}, (), f"\n\n**Article URL**: <{YOUTUBE_URL}>"),
        ({}, ("file-youtube",), ""),
    ],
)
def test_ask_resolves_missing_search_metadata_from_the_store(
    client, file_urls, citation_ids, source_line
):
    client.responses.create.return_value = response(
        f"Paste the video URL.{source_line}", file_urls=file_urls, citation_ids=citation_ids
    )
    client.vector_stores.files.list.return_value = [
        SimpleNamespace(
            id="file-youtube",
            vector_store_id=STORE_ID,
            status="completed",
            attributes={
                "source": "optisigns-zendesk",
                "article_id": "360051014713",
                "section_id": "26324076807315",
                "content_hash": "0" * 64,
                "article_url": YOUTUBE_URL,
            },
        )
    ]

    assert ask_chatbot(client, MODEL, STORE_ID, QUESTION) == (
        f"Paste the video URL.\n\nArticle URL: {YOUTUBE_URL}"
    )
    client.vector_stores.files.list.assert_called_once_with(STORE_ID)


def test_ask_caps_source_urls_at_three(client):
    urls = {f"file-{i}": f"{YOUTUBE_URL}-{i}" for i in range(4)}
    client.responses.create.return_value = response(
        "Follow the instructions.", file_urls=urls, citation_ids=list(urls)
    )

    answer = ask_chatbot(client, MODEL, STORE_ID, QUESTION)

    assert answer.count("Article URL:") == 3
    assert urls["file-3"] not in answer


def test_ask_uses_fallback_for_an_unsourced_answer(client):
    client.responses.create.return_value = response(
        "The answer is 42.\nArticle URL: https://example.com/unrelated",
        file_urls={"file-youtube": YOUTUBE_URL},
    )

    assert ask_chatbot(client, MODEL, STORE_ID, "What is the capital of Mars?") == NO_SOURCE_REPLY


def test_ask_rejects_a_source_url_that_only_matches_a_prefix(client):
    client.responses.create.return_value = response(
        f"Try these steps.\nArticle URL: {YOUTUBE_URL}-unknown",
        file_urls={"file-youtube": YOUTUBE_URL},
    )

    assert ask_chatbot(client, MODEL, STORE_ID, QUESTION) == NO_SOURCE_REPLY


def test_ask_reports_failed_retrieval(client):
    client.responses.create.return_value = response("Text", search_status="failed")

    with pytest.raises(ChatbotError, match="File Search did not complete"):
        ask_chatbot(client, MODEL, STORE_ID, QUESTION)


def test_ask_rejects_blank_questions_without_a_request(client):
    with pytest.raises(ValueError, match="Question must not be empty"):
        ask_chatbot(client, MODEL, STORE_ID, " ")

    client.responses.create.assert_not_called()


def test_cli_ask_uses_configured_model_and_store(client, capsys, monkeypatch):
    client.responses.create.return_value = response(
        "Open Files/Assets.", file_urls={"file-youtube": YOUTUBE_URL},
        citation_ids=["file-youtube"],
    )
    context = MagicMock()
    context.__enter__.return_value = client
    monkeypatch.setattr(main, "load_environment", lambda: None)
    monkeypatch.setattr(main, "openai_client", lambda: context)
    monkeypatch.setenv("OPENAI_MODEL", MODEL)
    monkeypatch.setenv("VECTOR_STORE_ID", STORE_ID)

    assert main.main(["ask", QUESTION]) == 0
    assert capsys.readouterr().out == f"Open Files/Assets.\n\nArticle URL: {YOUTUBE_URL}\n"
    config = client.responses.create.call_args.kwargs
    assert config["model"] == MODEL
    assert config["tools"] == [{"type": "file_search", "vector_store_ids": [STORE_ID]}]
