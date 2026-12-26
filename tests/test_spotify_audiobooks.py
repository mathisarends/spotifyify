import httpx2
import pytest
from pydantic import ValidationError

from spotifyify import Audiobook, Chapter, SimplifiedChapter, SpotifyClient
from tests.conftest import paging


@pytest.fixture
def book():
    return {
        "authors": [{"name": "Author"}],
        "copyrights": [],
        "description": "Book",
        "html_description": "<p>Book</p>",
        "explicit": False,
        "external_urls": {},
        "href": "book",
        "id": "book",
        "images": [],
        "languages": ["de"],
        "media_type": "audio",
        "name": "Name",
        "narrators": [],
        "publisher": "Publisher",
        "type": "audiobook",
        "uri": "spotify:audiobook:book",
        "total_chapters": None,
    }


@pytest.fixture
def chapter():
    return {
        "audio_preview_url": None,
        "chapter_number": 1,
        "description": "Chapter",
        "html_description": "Chapter",
        "duration_ms": 123,
        "explicit": False,
        "external_urls": {},
        "href": "chapter",
        "id": "first",
        "images": [],
        "is_playable": True,
        "languages": ["de"],
        "name": "Opening",
        "release_date": "2026",
        "release_date_precision": "year",
        "type": "chapter",
        "uri": "spotify:chapter:first",
    }


@pytest.mark.asyncio
async def test_audiobook_catalog_and_chapter_pages(book, chapter):
    full = {**book, "total_chapters": 1, "chapters": paging(items=[chapter])}
    full_chapter = {**chapter, "audiobook": book}
    replies = {
        "/v1/audiobooks/book": full,
        "/v1/chapters/first": full_chapter,
        "/v1/audiobooks": {"audiobooks": [full, None]},
        "/v1/chapters": {"chapters": [full_chapter, None]},
        "/v1/audiobooks/book/chapters": paging(items=[chapter]),
        "/v1/search": {"audiobooks": paging(items=[book])},
    }

    def respond(request):
        assert request.url.params["market"] == "DE"
        return httpx2.Response(200, json=replies[request.url.path])

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        books = client.audiobooks
        page = await books.search("title", market="DE")
        result = await books.get("book", market="DE")
        batch = await books.get_many(["book", "missing"], market="DE")
        items = [c async for c in books.iter_chapters("book", market="de")]
        part = await client.chapters.get("first", market="DE")
        parts = await client.chapters.get_many(["first", "missing"], market="de")
    assert page.items[0].total_chapters is None
    assert isinstance(result, Audiobook)
    assert batch == [result, None]
    assert result.total_chapters == 1
    assert isinstance(items[0], SimplifiedChapter)
    assert result.chapters.items == items
    assert isinstance(part, Chapter)
    assert parts == [part, None]
    assert part.audiobook.total_chapters is None


def test_full_book_still_requires_a_chapter_count(book):
    with pytest.raises(ValidationError, match="total_chapters"):
        Audiobook.model_validate({**book, "chapters": paging()})


@pytest.mark.asyncio
async def test_library_supports_books_and_mixed_uri_types(book):
    seen = []

    def respond(request):
        if request.url.path == "/v1/me/audiobooks":
            return httpx2.Response(200, json=paging(items=[book]))
        seen.append((request.method, request.url.path, request.url.params["uris"]))
        if request.method == "GET":
            return httpx2.Response(200, json=[True])
        return httpx2.Response(204)

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        library = client.library
        books = [b async for b in library.iter_saved_audiobooks()]
        await library.save_audiobooks(["book"])
        await library.remove_audiobooks(["book"])
        assert await library.check_audiobooks(["book"]) == [True]
        await library.save(["spotify:playlist:list", "spotify:track:song"])
    assert books[0].id == "book"
    assert seen == [
        ("PUT", "/v1/me/library", "spotify:audiobook:book"),
        ("DELETE", "/v1/me/library", "spotify:audiobook:book"),
        ("GET", "/v1/me/library/contains", "spotify:audiobook:book"),
        ("PUT", "/v1/me/library", "spotify:playlist:list,spotify:track:song"),
    ]
