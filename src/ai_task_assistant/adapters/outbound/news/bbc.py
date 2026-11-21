"""Bounded public BBC discovery and article reads; no credentials or implicit retries."""

import asyncio
import re
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

from ai_task_assistant.application.ports.news import NewsArticle
from ai_task_assistant.domain.errors import TransientProviderError

_HOSTS = frozenset({"www.bbc.co.uk", "bbc.co.uk", "www.bbc.com", "bbc.com", "feeds.bbci.co.uk"})
_ALIASES = {
    "công nghệ": "technology",
    "khoa học": "science",
    "thế giới": "world",
    "kinh tế": "business",
    "kinh doanh": "business",
    "sức khỏe": "health",
    "sức khoẻ": "health",
    "chính trị": "politics",
    "môi trường": "climate",
    "biến đổi khí hậu": "climate change",
    "trí tuệ nhân tạo": "artificial intelligence",
}
_FEEDS = {"technology", "science", "world", "business", "health", "politics"}
_MAX_BYTES = 2 * 1024 * 1024


def _safe_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and parts.hostname in _HOSTS
            and parts.port in (None, 443)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def _article_url(url: str, base: str) -> str | None:
    absolute = urljoin(base, url)
    if not _safe_url(absolute):
        return None
    parts = urlsplit(absolute)
    if parts.hostname == "feeds.bbci.co.uk":
        return None
    if not re.fullmatch(
        r"/news/(?:articles/[a-zA-Z0-9]+|[a-zA-Z0-9-]+-\d+)(?:\.stm)?/?", parts.path
    ):
        return None
    return urlunsplit(("https", "www.bbc.co.uk", parts.path.rstrip("/"), "", ""))


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.title: list[str] = []
        self.paragraphs: list[str] = []
        self._stack: list[str] = []
        self._capture: str | None = None
        self._parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a" and attributes.get("href"):
            self.links.append(attributes["href"])
        if tag not in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }:
            self._stack.append(tag)
        if (
            tag in {"h1", "p"}
            and "article" in self._stack
            and not set(self._stack) & {"nav", "aside", "footer", "script", "style", "figcaption"}
            and "PromoHeadline" not in attributes.get("class", "")
        ):
            self._capture = tag
            self._parts = []

    def handle_endtag(self, tag):
        if tag == self._capture:
            text = " ".join("".join(self._parts).split())
            if text:
                (self.title if tag == "h1" else self.paragraphs).append(text)
            self._capture = None
        if tag in self._stack:
            position = len(self._stack) - 1 - self._stack[::-1].index(tag)
            del self._stack[position:]

    def handle_data(self, data):
        if self._capture:
            self._parts.append(data)


class BbcNewsSource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def _read(self, url: str) -> str:
        try:
            async with asyncio.timeout(8):
                for _ in range(5):
                    if not _safe_url(url):
                        raise ValueError("Unsafe BBC redirect")
                    async with self._client.stream(
                        "GET",
                        url,
                        follow_redirects=False,
                        timeout=8,
                        headers={"User-Agent": "AI-Task-Assistant/1.0"},
                    ) as response:
                        if response.is_redirect:
                            url = urljoin(url, response.headers.get("location", ""))
                            continue
                        response.raise_for_status()
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > _MAX_BYTES:
                                raise ValueError("BBC response too large")
                        return content.decode("utf-8", errors="replace")
                raise ValueError("Too many BBC redirects")
        except (httpx.HTTPError, TimeoutError, ValueError):
            raise TransientProviderError("BBC news is temporarily unavailable") from None

    async def articles(self, topic: str, *, limit: int = 5) -> list[NewsArticle]:
        if not topic.strip() or not 1 <= limit <= 5:
            raise ValueError("A topic and a limit between one and five are required")
        query = _ALIASES.get(topic.strip().casefold(), topic.strip())
        seen: set[str] = set()
        results: list[NewsArticle] = []
        failed = False
        discovery_succeeded = False

        async def collect(urls: list[str], base: str, *, rss: bool = False):
            nonlocal failed
            for candidate in urls:
                url = _article_url(candidate, base)
                if url is None or url in seen or len(seen) >= 25:
                    continue
                seen.add(url)
                try:
                    page = _Page()
                    page.feed(await self._read(url))
                except TransientProviderError:
                    failed = True
                    continue
                body = "\n\n".join(page.paragraphs)
                title = " ".join(page.title)
                # RSS has no topic-ranking guarantee; require every significant keyword.
                keywords = re.findall(r"\w+", query.casefold())
                if rss and not all(word in f"{title} {body}".casefold() for word in keywords):
                    continue
                if not title or len(body) < 200:
                    continue
                if len(body) > 6000:
                    marker = "\n[Excerpt: article truncated]"
                    body = body[: 6000 - len(marker)] + marker
                results.append(NewsArticle(title, url, body))
                if len(results) >= limit:
                    return

        for number in range(1, 4):
            search = "https://www.bbc.co.uk/search?" + urlencode({"q": query, "page": number})
            try:
                page = _Page()
                page.feed(await self._read(search))
                discovery_succeeded = True
            except TransientProviderError:
                failed = True
                continue
            await collect(page.links, search)
            if len(results) >= limit:
                return results
        feed_category = query if query in _FEEDS else ""
        feed = (
            f"https://feeds.bbci.co.uk/news/{feed_category + '/' if feed_category else ''}rss.xml"
        )
        try:
            xml = ElementTree.fromstring(await self._read(feed))
            discovery_succeeded = True
            await collect([node.text or "" for node in xml.findall(".//item/link")], feed, rss=True)
        except (TransientProviderError, ElementTree.ParseError):
            failed = True
        if not results and failed and not discovery_succeeded:
            raise TransientProviderError("BBC news is temporarily unavailable")
        return results
