from dataclasses import replace
from pathlib import Path

import pytest

from src.config import Section
from src.services.markdown import render_article, save_articles
from src.services.scraper import Article


@pytest.fixture
def article():
    fragment = Path(__file__).with_name("fixtures").joinpath("article.html")
    return Article(
        id=123,
        section=Section(42, "Example Apps", "example-apps"),
        title="Café Setup",
        body=fragment.read_text(encoding="utf-8"),
        html_url="https://support.optisigns.com/hc/en-us/articles/123-Cafe-Setup",
        locale="en-us",
        created_at=None,
        updated_at=None,
        edited_at=None,
    )


def test_render_preserves_article_content_and_removes_boilerplate(article):
    markdown = render_article(article)

    assert markdown.startswith(f"# Café Setup\n\nArticle URL: {article.html_url}\n\n")
    assert '[Setup](#setup)' in markdown
    assert '<a id="setup"></a>\n\n## Setup' in markdown
    assert '<a id="legacy-target"></a>Read the [related guide](../articles/456).' in markdown
    assert "### Run commands" in markdown
    assert "Open `example_config` first." in markdown
    assert '````python\ndef hello():\n    return "```"\n````' in markdown
    assert "Keep this paragraph." in markdown
    assert '- <a id="first-step"></a>First step' in markdown
    assert "| Setting | Value |" in markdown
    assert "| Enabled | Yes |" in markdown
    assert "![Setup screen](../images/screen.png)" in markdown
    for boilerplate in (
        "Help Center navigation", "Site links", "Advertisement", "Previous article",
        "script-content", "display: none",
    ):
        assert boilerplate not in markdown


def test_save_writes_utf8_and_keeps_path_when_title_changes(article, tmp_path):
    [path] = save_articles([article], tmp_path)
    assert path.relative_to(tmp_path) == Path("example-apps/123-cafe-setup.md")
    content = path.read_bytes()
    assert content == render_article(article).encode("utf-8")
    assert content.endswith(b"\n")
    assert b"\r" not in content
    original_mtime = path.stat().st_mtime_ns

    assert save_articles([article], tmp_path) == [path]
    assert path.stat().st_mtime_ns == original_mtime

    renamed = replace(article, title="Updated Café Setup")
    assert save_articles([renamed], tmp_path) == [path]
    assert set(path.parent.iterdir()) == {path}
    assert path.read_text(encoding="utf-8").startswith("# Updated Café Setup\n")


def test_render_error_does_not_leave_partial_batch(article, tmp_path):
    broken = replace(article, id=456, body="<nav>Only navigation</nav>")

    with pytest.raises(ValueError, match="Article 456 has no Markdown content"):
        save_articles([article, broken], tmp_path)

    assert not list(tmp_path.iterdir())
