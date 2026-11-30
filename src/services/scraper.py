"""Read public articles from the configured Zendesk sections."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config import Section

BASE_URL = "https://support.optisigns.com/api/v2/help_center"
LOCALE = "en-us"
YOUTUBE_SECTION_ID = 26324076807315
YOUTUBE_ARTICLE_ID = 360051014713
MIN_ARTICLES = 30
REQUEST_TIMEOUT = (5, 30)


class ZendeskError(RuntimeError):
    """A fetch failed or produced an incomplete dataset."""


@dataclass(frozen=True)
class Article:
    id: int
    section: Section
    title: str
    body: str
    html_url: str
    locale: str
    created_at: str | None
    updated_at: str | None
    edited_at: str | None


def _parse_article(row: dict, section: Section) -> Article:
    try:
        article_id = row["id"]
        title, body, html_url = row["title"], row["body"], row["html_url"]
        if type(article_id) is not int or article_id <= 0:
            raise ValueError("invalid article ID")
        if row["section_id"] != section.id or row["locale"] != LOCALE:
            raise ValueError("unexpected section or locale")
        if not all(isinstance(value, str) and value.strip() for value in (title, body, html_url)):
            raise ValueError("title, HTML body, and URL must be nonempty strings")
        return Article(
            id=article_id,
            section=section,
            title=title,
            body=body,
            html_url=html_url,
            locale=row["locale"],
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
            edited_at=row.get("edited_at"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ZendeskError(f"Invalid article in section {section.id}: {exc}") from exc


def _section_articles(session: requests.Session, section: Section) -> Iterator[Article]:
    endpoint = f"{BASE_URL}/{LOCALE}/sections/{section.id}/articles.json"
    expected_page = urlsplit(endpoint)
    url = endpoint
    seen_pages: set[str] = set()
    while url:
        if url in seen_pages:
            raise ZendeskError(f"Pagination loop in section {section.id}")
        seen_pages.add(url)

        try:
            response = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=False)
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError(f"unexpected HTTP status {response.status_code}")
            payload = response.json()
            rows = payload["articles"]
            next_page = payload["next_page"]
            if not isinstance(rows, list):
                raise ValueError("articles must be a list")
            if next_page is not None and (not isinstance(next_page, str) or not next_page):
                raise ValueError("next_page must be a URL or null")
        except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
            raise ZendeskError(f"Could not read section {section.id} at {url}: {exc}") from exc

        for row in rows:
            yield _parse_article(row, section)

        if next_page is None:
            break
        url = urljoin(url, next_page)
        if urlsplit(url)._replace(query="") != expected_page:
            raise ZendeskError(f"Unexpected pagination URL in section {section.id}")


def fetch_articles(sections: Sequence[Section]) -> list[Article]:
    """Fetch the entire scope and return one record per article ID."""
    articles: dict[int, Article] = {}
    retries = Retry(
        total=3,
        allowed_methods={"GET"},
        status_forcelist={429, 500, 502, 503, 504},
        backoff_factor=0.5,
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retries))
        for section in sections:
            for article in _section_articles(session, section):
                articles.setdefault(article.id, article)
    return list(articles.values())


def fetch_initial_articles(sections: Sequence[Section]) -> list[Article]:
    """Fetch articles and check the initial dataset requirements."""
    articles = fetch_articles(sections)
    has_required_article = any(
        article.id == YOUTUBE_ARTICLE_ID and article.section.id == YOUTUBE_SECTION_ID
        for article in articles
    )
    if not has_required_article:
        raise ZendeskError(f"Missing required YouTube article {YOUTUBE_ARTICLE_ID}")
    if len(articles) < MIN_ARTICLES:
        raise ZendeskError(f"Expected at least {MIN_ARTICLES} unique articles, got {len(articles)}")
    return articles
