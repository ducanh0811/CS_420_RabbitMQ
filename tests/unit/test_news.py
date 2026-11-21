import asyncio

import httpx
import pytest

from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.news.bbc import BbcNewsSource
from ai_task_assistant.application.ports.ai import ExecutionConfig
from ai_task_assistant.application.ports.news import NewsArticle
from ai_task_assistant.domain.errors import TransientProviderError
from ai_task_assistant.features.news.handler import NewsHandler


async def test_failed_news_attempt_cancels_and_awaits_all_sibling_model_calls():
    from ai_task_assistant.adapters.outbound.news.fake import FakeNewsSource

    started = asyncio.Event()
    blocked = asyncio.Event()
    active = set()
    baseline = asyncio.all_tasks()

    class Model:
        async def generate(self, *, prompt, config):
            current = asyncio.current_task()
            active.add(current)
            try:
                if "number 1." in prompt:
                    await started.wait()
                    raise TransientProviderError("temporary failure")
                started.set()
                await blocked.wait()
            finally:
                active.discard(current)

    try:
        with pytest.raises(TransientProviderError):
            await NewsHandler(Model(), FakeNewsSource()).handle("topic", config=ExecutionConfig())
        assert not active, "Provider calls outlived the failed NEWS attempt"
    finally:
        abandoned = asyncio.all_tasks() - baseline
        for task in abandoned:
            task.cancel()
        await asyncio.gather(*abandoned, return_exceptions=True)


def article_html(title="Technology report", body=None):
    body = body or "Technology scientists published their research findings today. " * 8
    return (
        f"<nav><p>Navigation</p></nav><main><article><h1>{title}</h1>"
        f'<div data-component="text-block"><p>{body}</p></div>'
        "<aside><p>Related stories</p></aside></article></main>"
    )


async def test_search_deduplicates_reads_body_and_maps_category():
    calls = []

    def respond(request):
        calls.append(request)
        if request.url.path == "/search":
            assert request.url.params["q"] == "technology"
            return httpx.Response(
                200,
                text=(
                    '<a href="/news/articles/abc123">Technology</a>'
                    '<a href="https://www.bbc.co.uk/news/articles/abc123?x=1">duplicate</a>'
                    '<a href="/news/videos/vid123">video</a>'
                    '<a href="https://evil.test/news/articles/no">evil</a>'
                ),
            )
        if request.url.path == "/news/articles/abc123":
            return httpx.Response(200, text=article_html())
        return httpx.Response(200, text="<rss/>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await BbcNewsSource(client).articles("công nghệ", limit=1)
    assert len(result) == 1
    assert result[0].title == "Technology report"
    assert "research findings" in result[0].text
    assert "Navigation" not in result[0].text
    assert "Related stories" not in result[0].text
    assert len([r for r in calls if r.url.path.startswith("/news/")]) == 1


async def test_search_paginates_and_rss_requires_relevant_readable_body():
    def respond(request):
        if request.url.path == "/search":
            if request.url.params["page"] == "2":
                return httpx.Response(200, text='<a href="/news/articles/second">report</a>')
            return httpx.Response(200, text="<html/>")
        if request.url.host == "feeds.bbci.co.uk":
            return httpx.Response(
                200,
                text=(
                    "<rss><channel><item><title>Technology report</title>"
                    "<link>https://www.bbc.co.uk/news/articles/empty</link>"
                    "<description>Technology snippet</description></item>"
                    "<item><title>Unrelated</title>"
                    "<link>https://www.bbc.co.uk/news/articles/unrelated</link>"
                    "</item></channel></rss>"
                ),
            )
        if request.url.path.endswith("second"):
            return httpx.Response(200, text=article_html())
        if request.url.path.endswith("empty"):
            return httpx.Response(200, text="<article><h1>Technology</h1></article>")
        return httpx.Response(200, text=article_html("Other", "Unrelated sports report. " * 30))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await BbcNewsSource(client).articles("technology")
    assert len(result) == 1
    assert result[0].url.endswith("second")


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.test/news/articles/x",
        "http://www.bbc.co.uk/news/articles/x",
        "https://www.bbc.co.uk:444/news/articles/x",
        "https://user@www.bbc.co.uk/news/articles/x",
    ],
)
async def test_rejects_unsafe_redirect_before_request(location):
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": location})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(TransientProviderError, match="BBC"):
            await BbcNewsSource(client).articles("technology")
    assert location not in calls


async def test_network_failure_sanitized():
    def respond(request):
        raise httpx.ReadTimeout("secret query", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(TransientProviderError, match="^BBC news is temporarily unavailable$"):
            await BbcNewsSource(client).articles("private topic")


async def test_long_article_is_honestly_bounded():
    def respond(request):
        if request.url.path == "/search":
            return httpx.Response(200, text='<a href="/news/articles/long">Technology</a>')
        return httpx.Response(200, text=article_html(body="Technology " * 1000))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await BbcNewsSource(client).articles("technology", limit=1)
    assert len(result[0].text) <= 6000
    assert result[0].text.endswith("[Excerpt: article truncated]")


async def test_article_excludes_promos_and_image_captions():
    def respond(request):
        if request.url.path == "/search":
            return httpx.Response(200, text='<a href="/news/articles/story">Technology</a>')
        return httpx.Response(
            200,
            text=article_html().replace(
                "</article>",
                "<figcaption><p>Image caption</p></figcaption>"
                '<p class="ssrcss-test-PromoHeadline">Unrelated promotion</p></article>',
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await BbcNewsSource(client).articles("technology", limit=1)
    assert "Image caption" not in result[0].text
    assert "Unrelated promotion" not in result[0].text


async def test_response_size_limit_becomes_sanitized_failure():
    def respond(request):
        return httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 1))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(TransientProviderError, match="^BBC news is temporarily unavailable$"):
            await BbcNewsSource(client).articles("technology")


class Source:
    def __init__(self, count):
        self.items = [
            NewsArticle(
                f"Title {i}", f"https://www.bbc.co.uk/news/articles/source{i}", f"Real body {i}"
            )
            for i in range(count)
        ]

    async def articles(self, topic, *, limit=5):
        return self.items


async def test_shortfall_does_not_call_model_or_invent_sources():
    model = FakeLanguageModel()
    result = await NewsHandler(model, Source(2)).handle("technology", config=ExecutionConfig())
    assert "2/5" in result.text
    assert model.calls == []


async def test_five_articles_keep_source_titles_and_links_outside_model_control():
    model = FakeLanguageModel("Bản tóm tắt")
    source = Source(5)
    result = await NewsHandler(model, source).handle(
        "technology", config=ExecutionConfig(max_output_tokens=500)
    )
    assert len(model.calls) == 5
    assert all("Vietnamese" in call.prompt for call in model.calls)
    assert all(call.config.max_output_tokens <= 100 for call in model.calls)
    for article in source.items:
        assert article.title in result.text
        assert article.url in result.text


async def test_excerpt_disclosure_is_outside_model_control():
    source = Source(5)
    source.items[0] = NewsArticle(
        "Long article", source.items[0].url, "Body [Excerpt: article truncated]"
    )
    result = await NewsHandler(FakeLanguageModel("Summary"), source).handle(
        "technology", config=ExecutionConfig()
    )
    assert "[Trích đoạn: bài nguồn dài hơn giới hạn đọc]" in result.text


@pytest.mark.parametrize("text,version", [(" ", "v1"), ("technology", "v2")])
async def test_news_rejects_invalid_input(text, version):
    with pytest.raises(ValueError):
        await NewsHandler(FakeLanguageModel(), Source(5)).handle(
            text, config=ExecutionConfig(prompt_version=version)
        )
