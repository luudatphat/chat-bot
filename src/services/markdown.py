"""Convert Zendesk article bodies and write deterministic Markdown files."""

import re
import unicodedata
from collections.abc import Sequence
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

from src.services.scraper import Article

NON_ARTICLE_CONTENT = (
    "script, style, template, noscript, "
    ".article-nav, .article-navigation, .article-votes, .article-subscribe, "
    ".ad, .ads, .ad-banner, .ad-container, .advertisement, .adsbygoogle, [data-ad-slot]"
)
BLOCK_ANCHOR_TAGS = {
    "blockquote", "div", "figure", "h1", "h2", "h3", "h4", "h5", "h6",
    "ol", "pre", "section", "table", "ul",
}


class ArticleConverter(MarkdownConverter):
    def convert_mdanchor(self, element, text, parent_tags):
        anchor = f'<a id="{escape(element["target"], quote=True)}"></a>'
        return f"\n\n{anchor}\n\n" if element.has_attr("block") else anchor

    def convert_br(self, element, text, parent_tags):
        if "_noformat" in parent_tags:
            return "\n"
        return super().convert_br(element, text, parent_tags)

    def convert_pre(self, element, text, parent_tags):
        if not text:
            return ""
        longest_run = max((len(run) for run in re.findall(r"`+", text)), default=0)
        fence = "`" * max(3, longest_run + 1)
        code = element.find("code")
        classes = element.get("class", []) + (code.get("class", []) if code else [])
        language = ""
        for class_name in classes:
            match = re.fullmatch(r"(?:language|lang)-([a-zA-Z0-9_+.-]+)", class_name)
            if match and match[1] != "auto":
                language = match[1]
                break
        if not text.endswith("\n"):
            text += "\n"
        return f"\n\n{fence}{language}\n{text}{fence}\n\n"


def _add_anchor_targets(soup: BeautifulSoup) -> None:
    for element in soup.select("[id], a[name]"):
        if element.find_parent("pre"):
            continue
        targets = dict.fromkeys((element.get("id"), element.get("name")))
        for target in filter(None, targets):
            anchor = soup.new_tag("mdanchor", attrs={"target": target})
            if element.name in BLOCK_ANCHOR_TAGS:
                anchor["block"] = ""
            if element.name in {"li", "p", "td", "th"}:
                element.insert(0, anchor)
            else:
                element.insert_before(anchor)


def render_article(article: Article) -> str:
    """Keep the article content, source links, and original anchor targets."""
    html = article.body.replace("\r\n", "\n").replace("\r", "\n")
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.select(NON_ARTICLE_CONTENT):
        if element.parent is not None:
            element.decompose()
    for nav in soup.select("nav, [role=navigation]"):
        if nav.parent is None:
            continue
        links = nav.select("a[href]")
        if links and all(link["href"].startswith("#") for link in links):
            nav.unwrap()
        else:
            nav.decompose()

    _add_anchor_targets(soup)
    converter = ArticleConverter(
        heading_style="ATX",
        bullets="-",
        autolinks=False,
        keep_inline_images_in=["td", "th", "h1", "h2", "h3", "h4", "h5", "h6"],
    )
    body = converter.convert_soup(soup)
    if not body.strip():
        raise ValueError(f"Article {article.id} has no Markdown content after cleanup")
    title = " ".join(article.title.split())
    return f"# {title}\n\nArticle URL: {article.html_url}\n\n{body.rstrip()}\n"


def article_filename(article: Article) -> str:
    title = unicodedata.normalize("NFKD", article.title)
    slug = title.encode("ascii", errors="ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:120].rstrip("-")
    return f"{article.id}-{slug or 'article'}.md"


def _article_path(article: Article, output_dir: Path) -> Path:
    section_dir = output_dir / article.section.slug
    existing = list(section_dir.glob(f"{article.id}-*.md"))
    if len(existing) > 1:
        raise ValueError(f"Multiple Markdown files for article {article.id} in {section_dir}")
    if existing:
        return existing[0]

    return section_dir / article_filename(article)


def _write_article(path: Path, content: bytes) -> None:
    if path.exists() and path.read_bytes() == content:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".article-", delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def save_articles(articles: Sequence[Article], output_dir: Path) -> list[Path]:
    """Render the batch before writing and replace each changed file atomically."""
    files = [
        (_article_path(article, output_dir), render_article(article).encode("utf-8"))
        for article in articles
    ]
    for path, content in files:
        _write_article(path, content)
    return [path for path, _ in files]
