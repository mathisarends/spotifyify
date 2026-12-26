from spotifyify import PlaybackState
from spotifyify.models import Disallows


def test_restrictions_use_the_wire_shape_and_preserve_legacy_access():
    payload = {
        "smart_shuffle": True,
        "actions": {"disallows": {"pausing": True, "seeking": False}},
    }
    state = PlaybackState.model_validate(payload)
    assert state.smart_shuffle is True
    assert isinstance(state.actions.disallows, Disallows)
    assert state.actions.pausing is True
    assert state.actions.seeking is False
    assert state.actions.skipping_next is None
    assert state.model_dump(mode="json", exclude_unset=True) == payload


def test_flat_playback_restrictions_remain_readable():
    state = PlaybackState.model_validate({"actions": {"pausing": True, "future": 1}})
    assert state.actions.disallows.pausing is True
    assert state.model_dump(exclude_unset=True)["actions"]["future"] == 1
