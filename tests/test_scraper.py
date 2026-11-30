import json
from unittest.mock import Mock

import pytest
import requests

from src.config import Section, load_sections
from src.services.scraper import (
    BASE_URL,
    REQUEST_TIMEOUT,
    YOUTUBE_ARTICLE_ID,
    YOUTUBE_SECTION_ID,
    ZendeskError,
    fetch_articles,
    fetch_initial_articles,
)

YOUTUBE = Section(YOUTUBE_SECTION_ID, "YouTube", "youtube")
ENDPOINT = f"{BASE_URL}/en-us/sections/{YOUTUBE.id}/articles.json"


def article_row(article_id):
    return {
        "id": article_id,
        "section_id": YOUTUBE.id,
        "locale": "en-us",
        "title": f"Article {article_id}",
        "body": "<p>Article body</p>",
        "html_url": f"https://support.optisigns.com/hc/en-us/articles/{article_id}",
    }


def response(rows, next_page=None):
    result = requests.Response()
    result.url = ENDPOINT
    result.status_code = 200
    result._content = json.dumps({"articles": rows, "next_page": next_page}).encode("utf-8")
    return result


def mock_get(monkeypatch, *results):
    get = Mock(side_effect=results)
    monkeypatch.setattr(requests.Session, "get", get)
    return get


def test_fetch_follows_next_page_and_deduplicates_by_id(monkeypatch):
    youtube = article_row(YOUTUBE_ARTICLE_ID)
    get = mock_get(
        monkeypatch,
        response([youtube], next_page="?page=2"),
        response([youtube, article_row(1)]),
    )

    articles = fetch_articles([YOUTUBE])

    assert len(articles) == 2
    assert articles[0].id == YOUTUBE_ARTICLE_ID
    assert articles[0].body == "<p>Article body</p>"
    assert [call.args[0] for call in get.call_args_list] == [ENDPOINT, f"{ENDPOINT}?page=2"]
    assert all(call.kwargs["timeout"] == REQUEST_TIMEOUT for call in get.call_args_list)


def test_fetch_reports_http_error_even_after_a_successful_page(monkeypatch):
    failure = requests.Response()
    failure.status_code = 503
    failure.url = f"{ENDPOINT}?page=2"
    mock_get(
        monkeypatch,
        response([article_row(YOUTUBE_ARTICLE_ID)], next_page="?page=2"),
        failure,
    )

    with pytest.raises(ZendeskError, match="503"):
        fetch_articles([YOUTUBE])


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([], "Missing required YouTube article"),
        ([article_row(YOUTUBE_ARTICLE_ID)], "Expected at least 30"),
    ],
)
def test_initial_fetch_requires_youtube_and_thirty_articles(monkeypatch, rows, error):
    mock_get(monkeypatch, response(rows))

    with pytest.raises(ZendeskError, match=error):
        fetch_initial_articles([YOUTUBE])


def test_daily_fetch_accepts_a_small_dataset_without_the_required_demo_article(monkeypatch):
    mock_get(monkeypatch, response([article_row(1)]))

    assert [article.id for article in fetch_articles([YOUTUBE])] == [1]


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([{**article_row(YOUTUBE_ARTICLE_ID), "locale": "fr"}], "unexpected section or locale"),
        ([{**article_row(YOUTUBE_ARTICLE_ID), "body": None}], "HTML body"),
    ],
)
def test_fetch_rejects_invalid_articles(monkeypatch, rows, error):
    mock_get(monkeypatch, response(rows))

    with pytest.raises(ZendeskError, match=error):
        fetch_articles([YOUTUBE])


@pytest.mark.parametrize(
    ("next_page", "error"),
    [
        (ENDPOINT, "Pagination loop"),
        ("https://example.com/articles.json", "Unexpected pagination URL"),
    ],
)
def test_fetch_rejects_invalid_pagination(monkeypatch, next_page, error):
    get = mock_get(monkeypatch, response([], next_page=next_page))

    with pytest.raises(ZendeskError, match=error):
        fetch_articles([YOUTUBE])
    assert get.call_count == 1


def test_load_sections_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "sections.json"
    path.write_text(json.dumps([
        {"id": 1, "name": "First", "slug": "first"},
        {"id": 1, "name": "Second", "slug": "second"},
    ]))

    with pytest.raises(ValueError, match="Section IDs must be unique"):
        load_sections(path)
