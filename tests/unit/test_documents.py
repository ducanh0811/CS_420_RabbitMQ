import httpx
import pytest

from ai_task_assistant.adapters.outbound.telegram.client import TelegramClient


async def test_download_file_fetches_authenticated_telegram_path():
    def respond(request):
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200, json={"ok": True, "result": {"file_path": "documents/a.txt"}}
            )
        assert request.url == "https://api.telegram.org/file/botsecret/documents/a.txt"
        return httpx.Response(200, content=b"hello")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await TelegramClient(client, "secret").download_file("file") == b"hello"


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "/absolute",
        "https://evil.test/a",
        "a?x=1",
        "a#x",
        "a/../b",
        r"a\b",
        "a/%2e%2e/b",
        "a//b",
    ],
)
async def test_download_rejects_unsafe_paths(path):
    from ai_task_assistant.domain.errors import PermanentProviderError

    def respond(request):
        assert request.url.path.endswith("/getFile")
        return httpx.Response(200, json={"ok": True, "result": {"file_path": path}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(PermanentProviderError):
            await TelegramClient(client, "secret").download_file("file")


async def test_download_caps_actual_bytes_without_trusting_declared_size():
    from ai_task_assistant.application.ports.documents import DocumentRejected

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"123"
            yield b"456"

    def respond(request):
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200, json={"ok": True, "result": {"file_path": "a", "file_size": 1}}
            )
        return httpx.Response(200, stream=Chunks())

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(DocumentRejected, match="large"):
            await TelegramClient(client, "secret").download_file("file", max_bytes=5)


@pytest.mark.parametrize(
    "status,error",
    [
        (404, "PermanentProviderError"),
        (302, "PermanentProviderError"),
        (429, "TransientProviderError"),
        (500, "TransientProviderError"),
    ],
)
async def test_download_sanitizes_http_failures(status, error):
    def respond(request):
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "a"}})
        return httpx.Response(status, text="secret", headers={"location": "https://evil.test"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(Exception) as caught:
            await TelegramClient(client, "secret").download_file("file")
        assert type(caught.value).__name__ == error
        assert "secret" not in str(caught.value)


class FileTelegram:
    def __init__(self, data):
        self.data = data
        self.calls = []

    async def download_file(self, file_id, *, max_bytes):
        self.calls.append((file_id, max_bytes))
        return self.data


def pdf_bytes(*, text="A useful document", pages=1, encrypted=False):
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=200, height=200)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("filename", ["notes.txt", "NOTES.MD", "notes.markdown"])
async def test_source_decodes_utf8_text(filename):
    from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource

    source = TelegramDocumentSource(FileTelegram("Xin ch\u00e0o".encode("utf-8")))
    assert await source.read(file_id="file", filename=filename) == "Xin ch\u00e0o"


async def test_source_extracts_textual_pdf_in_subprocess():
    from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource

    source = TelegramDocumentSource(FileTelegram(pdf_bytes()))
    assert "A useful document" in await source.read(file_id="file", filename="notes.pdf")


@pytest.mark.parametrize(
    "filename,data,explanation",
    [
        ("a.docx", b"word", "TXT"),
        ("a.txt", b"\xff", "UTF-8"),
        ("a.txt", b"   ", "empty"),
        ("a.txt", b"a" * 60001, "60,000"),
        ("a.txt", b"a" * (5 * 1024 * 1024 + 1), "large"),
        ("a.pdf", b"bad pdf private content", "PDF"),
    ],
)
async def test_source_rejects_invalid_documents(filename, data, explanation):
    from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource
    from ai_task_assistant.application.ports.documents import DocumentRejected

    with pytest.raises(DocumentRejected, match=explanation):
        await TelegramDocumentSource(FileTelegram(data)).read(file_id="file", filename=filename)


@pytest.mark.parametrize(
    "options,explanation",
    [
        ({"encrypted": True}, "encrypted"),
        ({"text": ""}, "scanned"),
        ({"pages": 101}, "100"),
        ({"text": "x" * 60001}, "60,000"),
    ],
)
async def test_source_rejects_pdf_limits(options, explanation):
    from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource
    from ai_task_assistant.application.ports.documents import DocumentRejected

    with pytest.raises(DocumentRejected, match=explanation):
        await TelegramDocumentSource(FileTelegram(pdf_bytes(**options))).read(
            file_id="file", filename="a.pdf"
        )


async def test_summary_descriptor_loads_document_but_legacy_text_is_not_decoded():
    from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
    from ai_task_assistant.application.ports.ai import ExecutionConfig
    from ai_task_assistant.application.ports.documents import DocumentRequest
    from ai_task_assistant.features.summarize.handler import SummarizeHandler

    class Source:
        async def read(self, *, file_id, filename):
            assert (file_id, filename) == ("file", "notes.md")
            return "Extracted information"

    model = FakeLanguageModel()
    descriptor = DocumentRequest("file", "notes.md")
    assert DocumentRequest.decode(descriptor.encode()) == descriptor
    handler = SummarizeHandler(model, Source())
    await handler.handle(descriptor.encode(), config=ExecutionConfig(prompt_version="file-v1"))
    assert "Extracted information" in model.calls[-1].prompt
    await handler.handle(descriptor.encode(), config=ExecutionConfig())
    assert descriptor.encode() in model.calls[-1].prompt


async def test_rejected_document_returns_explanation_without_ai():
    from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
    from ai_task_assistant.application.ports.ai import ExecutionConfig
    from ai_task_assistant.application.ports.documents import DocumentRejected, DocumentRequest
    from ai_task_assistant.features.summarize.handler import SummarizeHandler

    class Source:
        async def read(self, **kwargs):
            raise DocumentRejected("This PDF is encrypted. Please upload an unlocked copy.")

    model = FakeLanguageModel()
    result = await SummarizeHandler(model, Source()).handle(
        DocumentRequest("file", "a.pdf").encode(), config=ExecutionConfig(prompt_version="file-v1")
    )
    assert "encrypted" in result.text
    assert not model.calls


@pytest.mark.parametrize(
    "descriptor",
    ["arbitrary text", "[]", "{}", '{"file_id":"x","filename":1}', '{"file_id":"","filename":"x"}'],
)
async def test_malformed_descriptor_is_useful_rejection(descriptor):
    from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
    from ai_task_assistant.application.ports.ai import ExecutionConfig
    from ai_task_assistant.features.summarize.handler import SummarizeHandler

    model = FakeLanguageModel()
    result = await SummarizeHandler(model).handle(
        descriptor, config=ExecutionConfig(prompt_version="file-v1")
    )
    assert result.text
    assert not model.calls


async def test_pdf_parsing_deadline_returns_useful_rejection():
    from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource
    from ai_task_assistant.application.ports.documents import DocumentRejected

    source = TelegramDocumentSource(FileTelegram(pdf_bytes()), parse_timeout=0.000001)
    with pytest.raises(DocumentRejected, match="too long"):
        await source.read(file_id="file", filename="a.pdf")


async def test_download_transport_exception_does_not_expose_authenticated_url():
    from ai_task_assistant.domain.errors import TransientProviderError

    def respond(request):
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "a"}})
        raise httpx.ReadTimeout(f"private URL {request.url}", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(TransientProviderError) as caught:
            await TelegramClient(client, "secret").download_file("file")
        assert "secret" not in str(caught.value)
        assert caught.value.__suppress_context__


async def test_oversized_telegram_metadata_does_not_start_download():
    from ai_task_assistant.application.ports.documents import DocumentRejected

    def respond(request):
        assert request.url.path.endswith("/getFile")
        return httpx.Response(
            200, json={"ok": True, "result": {"file_path": "a", "file_size": 6 * 1024 * 1024}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(DocumentRejected, match="large"):
            await TelegramClient(client, "secret").download_file("file")
