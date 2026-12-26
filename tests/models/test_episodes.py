import pytest
from pydantic import ValidationError

from spotifyify import PagingShowEpisodes, PagingSimplifiedEpisode
from spotifyify.models import ChapterObjectType, EpisodeObjectType
from tests.conftest import episode, paging


def test_show_pages_accept_chapters_mixed_with_episodes_and_unavailable_items():
    page = PagingShowEpisodes.model_validate(
        paging(
            items=[
                episode(type="episode"),
                episode(type="chapter", uri="spotify:chapter:c"),
                None,
            ]
        )
    )
    assert page.items[0].type is EpisodeObjectType.episode
    assert page.items[1].type is ChapterObjectType.chapter
    assert page.items[2] is None
    assert page.model_dump(mode="json")["items"][1]["type"] == "chapter"


def test_chapter_is_not_a_valid_episode_search_result():
    with pytest.raises(ValidationError):
        PagingSimplifiedEpisode.model_validate(paging(items=[episode(type="chapter")]))
