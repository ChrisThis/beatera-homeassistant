"""Who is who, and modes on players that are not Beatera's (Sonos, Chromecast, …)."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.components import media_source
from homeassistant.components.media_player import MediaPlayerEntityFeature as Feature
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from custom_components.beatera import speakers
from custom_components.beatera.const import CONF_MODE_PLAYERS, DOMAIN
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from .conftest import API, PLAYER, URL
from .test_init import PLAYER_ENTITY, setup

SONOS = "media_player.sonos"
QUEUE = Feature.PLAY_MEDIA | Feature.VOLUME_SET | Feature.MEDIA_ENQUEUE
PLAIN = Feature.PLAY_MEDIA | Feature.VOLUME_SET


def song(number: int) -> dict:
    return {
        "id": number, "type": "recording", "title": f"Lied {number}", "artist": "Queen", "album": "Magic", "duration": 200_000,
        "image": None, "url": f"{URL}/media/file/token{number}", "mime": "audio/mpeg",
    }


class Clock:
    """The time the queues measure with."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    clock = Clock()
    with patch.object(speakers, "_now", clock), patch.object(speakers, "_sleep", AsyncMock()):
        yield clock


@pytest.fixture
def queue(server):
    """Beatera hands out the songs 1 to 7, three at a time, and notes what it is asked and told."""
    asked: list[dict] = []
    told: list[dict] = []

    async def answer(method, url, data):
        asked.append(data)
        left = [number for number in range(1, 8) if number not in data["after"]]
        return AiohttpClientMockResponse(method, url, json={
            "items": [song(number) for number in left[:3]], "more": len(left) > 3, "volume": 0.3, "shuffle": False, "fade": 0, "busy": "replace",
            "user": {"id": 1, "name": "Chris", "own": True},
        })

    async def report(method, url, data):
        told.append(data)
        return AiohttpClientMockResponse(method, url, json={"counted": True})

    server.post(f"{API}/modes/4/queue", side_effect=answer)
    server.post(f"{API}/playback/report", side_effect=report)
    return asked, told


def player(hass, state: str, features=QUEUE, **attributes) -> None:
    hass.states.async_set(SONOS, state, {"friendly_name": "Sonos Küche", "supported_features": int(features), **attributes})


def commands(hass):
    return async_mock_service(hass, "media_player", "play_media"), async_mock_service(hass, "media_player", "volume_set")


def media(call) -> tuple[str, str | None]:
    return call.data["media_content_id"].rsplit("/", 1)[-1], call.data.get("enqueue")


async def settle(hass, seconds: float = 0) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)
    if seconds:
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await hass.async_block_till_done(wait_background_tasks=True)


async def start(hass, **data) -> dict:
    answer = await hass.services.async_call(DOMAIN, "start_mode", {"mode": "Romantik", ATTR_ENTITY_ID: [SONOS], **data}, blocking=True, return_response=True)
    await settle(hass)
    return answer["results"][0]


async def person(hass, name: str = "Anna") -> Context:
    user = await hass.auth.async_create_user(name)
    hass.states.async_set(f"person.{name.lower()}", "home", {"friendly_name": name, "user_id": user.id})
    return Context(user_id=user.id)


async def test_persons_are_assigned_in_the_options(hass, server, entry):
    await setup(hass, entry)
    await person(hass)
    hass.states.async_set("person.gast", "not_home", {"friendly_name": "Gast"})
    server.get(f"{API}/house/persons", json={
        "persons": [{"person": "person.anna", "name": "Anna", "user": None}, {"person": "person.oma", "name": "Oma", "user": 2}],
        "users": [{"id": 1, "name": "Chris", "own": True}, {"id": 2, "name": "Anna", "own": False}],
    })
    server.put(f"{API}/house/persons", json={"persons": [], "users": []})

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "persons"})
    assert result["type"] is FlowResultType.FORM
    assert list(result["data_schema"].schema) == ["Anna (person.anna)", "Gast (person.gast)"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"Anna (person.anna)": "2", "Gast (person.gast)": "0"})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    sent = next(call[2] for call in server.mock_calls if call[0] == "PUT")["persons"]
    # What Home Assistant knows, and untouched what was entered in Beatera for somebody it does not know.
    assert sent == [
        {"person": "person.anna", "name": "Anna", "user": 2}, {"person": "person.gast", "name": "Gast", "user": None}, {"person": "person.oma", "name": "Oma", "user": 2},
    ]


async def test_the_button_of_a_mode_plays_where_the_options_say(hass, server, entry, queue, clock):
    await setup(hass, entry)
    played, _ = commands(hass)
    player(hass, "idle")

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "modes"})
    assert list(result["data_schema"].schema) == ["Romantik"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"Romantik": [SONOS]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MODE_PLAYERS] == {"4": [SONOS]}

    button = next(state.entity_id for state in hass.states.async_all("button") if "romantik" in state.entity_id)
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: button}, blocking=True)
    await settle(hass)
    assert [media(call) for call in played] == [("1", "replace")]
    # Only the speaker was meant: Beatera's own players are left alone.
    assert not [call for call in server.mock_calls if str(call[1]).endswith("/modes/4/start")]


async def test_the_person_who_acts_is_passed_along(hass, server, entry, queue, clock):
    asked, told = queue
    await setup(hass, entry)
    _played, _ = commands(hass)
    player(hass, "idle")
    context = await person(hass)
    server.post(f"{API}/modes/4/start", json={"results": [{"player": PLAYER["id"], "name": PLAYER["name"], "result": "started"}]})

    await hass.services.async_call(DOMAIN, "start_mode", {"mode": "Romantik", ATTR_ENTITY_ID: [PLAYER_ENTITY, SONOS]}, blocking=True, context=context)
    await settle(hass)
    assert next(call[2] for call in server.mock_calls if str(call[1]).endswith("/modes/4/start"))["person"] == "person.anna"
    assert asked[0]["person"] == "person.anna"
    assert asked[0]["player"] == "Sonos Küche"
    player(hass, "playing", media_content_id=song(1)["url"])
    await settle(hass)
    assert told[0]["person"] == "person.anna"

    # An automation has no user; it can name the person itself, or nobody.
    await start(hass, person="person.gast")
    assert asked[-1]["person"] == "person.gast"
    await start(hass)
    assert "person" not in asked[-1]


async def test_a_song_from_the_media_browser_counts_for_the_person_who_played_it(hass, server, entry, queue, clock):
    _, told = queue
    await setup(hass, entry)
    played, _ = commands(hass)
    player(hass, "idle", PLAIN)
    context = await person(hass)
    server.post(f"{API}/playback/prepare", json={"kind": "audio", "mode": "convert", "lossless": False, "duration": 200_000, "url": "/media/converted/abc"})

    await hass.services.async_call("media_player", "play_media", {ATTR_ENTITY_ID: SONOS, "media_content_id": "media-source://beatera/song/11", "media_content_type": "music"}, blocking=True, context=context)
    resolved = await media_source.async_resolve_media(hass, "media-source://beatera/song/11", SONOS)
    assert (resolved.url, resolved.mime_type) == (f"{URL}/media/converted/abc", "audio/mp4")
    prepared = next(call[2] for call in server.mock_calls if str(call[1]).endswith("/playback/prepare"))
    assert prepared == {"type": "recording", "id": 11, "person": "person.anna"}

    # The speaker plays it to the end: Beatera hears of the start and of the end.
    player(hass, "playing", PLAIN, media_content_id=resolved.url)
    await settle(hass)
    clock.now += 195
    player(hass, "idle", PLAIN)
    await settle(hass)
    assert [(report["id"], report.get("ended"), report["person"], report["device"], report["source"]) for report in told] == [
        (11, None, "person.anna", "Sonos Küche", "home_assistant"), (11, "finished", "person.anna", "Sonos Küche", "home_assistant"),
    ]
    assert told[0]["play"] == told[1]["play"]
    assert told[1]["played"] == 195_000
    assert SONOS not in speakers.hub(hass).queues
    # Nothing is started by itself after a single song.
    assert len(played) == 1


async def test_a_mode_runs_on_a_player_with_a_queue(hass, server, entry, queue, clock):
    asked, told = queue
    await setup(hass, entry)
    played, volumes = commands(hass)
    player(hass, "idle")

    result = await start(hass, volume=40, fade=4)
    assert result == {"player": SONOS, "name": "Sonos Küche", "result": "started"}
    assert asked[0] == {"count": speakers.BATCH, "after": [], "by": "Home Assistant", "player": "Sonos Küche"}
    # Silent first, the first song instead of what the player had, then louder step by step.
    assert [media(call) for call in played] == [("1", "replace")]
    assert [call.data["volume_level"] for call in volumes] == [0.0, 0.1, 0.2, 0.3, 0.4]
    assert played[0].data["media_content_id"].startswith("media-source://beatera/speaker/")
    resolved = await media_source.async_resolve_media(hass, played[0].data["media_content_id"], SONOS)
    assert (resolved.url, resolved.mime_type) == (song(1)["url"], "audio/mpeg")

    # It plays: the next two are put behind it, and Beatera hears that the first one started.
    player(hass, "playing", media_content_id=song(1)["url"])
    await settle(hass)
    assert [media(call) for call in played[1:]] == [("2", "add"), ("3", "add")]
    assert [(report["id"], report.get("ended"), report["played"]) for report in told] == [(1, None, 0)]

    # The player goes on by itself; the list is filled behind it, with what it has not got yet.
    clock.now += 199
    player(hass, "playing", media_content_id=song(2)["url"])
    await settle(hass)
    assert asked[1] == {"count": speakers.BATCH, "after": [1, 2, 3]}
    assert [media(call) for call in played[3:]] == [("4", "add")]
    assert [(report["id"], report.get("ended")) for report in told[1:]] == [(1, "finished"), (2, None)]
    assert told[1]["played"] == 199_000

    # Skipped on the speaker after a few seconds.
    clock.now += 5
    player(hass, "playing", media_content_id=song(3)["url"])
    await settle(hass)
    assert [(report["id"], report.get("ended")) for report in told[3:]] == [(2, "next"), (3, None)]
    assert media(played[-1]) == ("5", "add")

    # Somebody plays something else there: the list is not filled any more.
    clock.now += 60
    player(hass, "playing", media_content_id="x-sonos-spotify:track", media_title="Fremd")
    await settle(hass)
    assert (told[-1]["id"], told[-1]["ended"], told[-1]["played"]) == (3, "replaced", 60_000)
    assert SONOS not in speakers.hub(hass).queues
    count = (len(played), len(told), len(asked))
    player(hass, "idle")
    player(hass, "playing", media_content_id="x-sonos-spotify:other")
    await settle(hass, 30)
    assert (len(played), len(told), len(asked)) == count


async def test_a_player_without_a_queue_gets_one_song_after_the_other(hass, server, entry, queue, clock):
    asked, told = queue
    await setup(hass, entry)
    played, volumes = commands(hass)
    player(hass, "idle", PLAIN)

    assert (await start(hass))["result"] == "started"
    assert [media(call) for call in played] == [("1", None)]
    assert [call.data["volume_level"] for call in volumes] == [0.3]
    # This player does not say what it plays.
    player(hass, "playing", PLAIN)
    await settle(hass)
    assert len(played) == 1

    # Paused in between: nothing happens. At the end of the song the next one is played.
    clock.now += 100
    player(hass, "paused", PLAIN)
    await settle(hass)
    clock.now += 500
    player(hass, "playing", PLAIN)
    await settle(hass)
    clock.now += 95
    player(hass, "idle", PLAIN)
    await settle(hass)
    assert [media(call) for call in played[1:]] == [("2", None)]
    assert (told[1]["id"], told[1]["ended"], told[1]["played"]) == (1, "finished", 195_000)

    # The player says where it is; jumped to the end counts as played to the end.
    clock.now += 20
    player(hass, "playing", PLAIN, media_position=190, media_position_updated_at=dt_util.utcnow().isoformat())
    await settle(hass)
    clock.now += 12
    player(hass, "idle", PLAIN)
    await settle(hass)
    assert [media(call) for call in played[2:]] == [("3", None)]

    # The fourth one has to be fetched first.
    player(hass, "playing", PLAIN)
    await settle(hass)
    clock.now += 200
    player(hass, "idle", PLAIN)
    await settle(hass)
    assert asked[1]["after"] == [1, 2, 3]
    assert [media(call) for call in played[3:]] == [("4", None)]

    # Stopped in the middle of a song: that was it.
    player(hass, "playing", PLAIN)
    await settle(hass)
    clock.now += 30
    player(hass, "idle", PLAIN)
    await settle(hass, 30)
    assert (told[-1]["id"], told[-1]["ended"]) == (4, "stopped")
    assert len(played) == 4
    assert SONOS not in speakers.hub(hass).queues


async def test_what_plays_already_is_kept_or_followed(hass, server, entry, queue, clock):
    _, told = queue
    await setup(hass, entry)
    played, volumes = commands(hass)
    player(hass, "playing", media_content_id="http://radio.test/jazz")

    assert (await start(hass, when_playing="keep"))["result"] == "kept"
    assert not played and not volumes
    assert (await start(hass, when_playing="append"))["result"] == "appended"
    assert [media(call) for call in played] == [("1", "add")]
    assert not volumes
    # What played before goes on; nothing is counted until it is our turn.
    player(hass, "playing", media_content_id="http://radio.test/jazz", media_title="Jazz")
    await settle(hass, 30)
    assert not told and SONOS in speakers.hub(hass).queues
    player(hass, "playing", media_content_id=song(1)["url"])
    await settle(hass)
    assert [report["id"] for report in told] == [1]
    assert [media(call) for call in played[1:]] == [("2", "add"), ("3", "add")]

    # Without a queue there is nothing to append to.
    player(hass, "playing", PLAIN, media_content_id="http://radio.test/jazz")
    await settle(hass)
    assert (await start(hass, when_playing="append"))["result"] == "kept"


async def test_players_that_cannot_or_will_not_do_not_break_anything(hass, server, entry, queue, clock):
    asked, told = queue
    await setup(hass, entry)

    assert (await start(hass))["result"] == "unavailable"
    player(hass, "idle", Feature.VOLUME_SET)
    assert (await start(hass))["result"] == "unsupported"
    assert not asked

    # A player that throws at every command.
    async def broken(call):
        raise RuntimeError("kaputt")

    hass.services.async_register("media_player", "play_media", broken)
    hass.services.async_register("media_player", "volume_set", broken)
    player(hass, "idle")
    assert (await start(hass, fade=5))["result"] == "failed"
    assert SONOS not in speakers.hub(hass).queues

    # One that names what it plays in its own way, has no volume, and never goes on by itself.
    played = async_mock_service(hass, "media_player", "play_media")
    player(hass, "playing", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE, media_content_id="spotify:old")
    assert (await start(hass, volume=50, fade=5))["result"] == "started"
    await settle(hass)
    # Still the old thing for a moment, then ours under a name of its own.
    assert not told
    player(hass, "playing", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE, media_content_id="queue:1")
    await settle(hass)
    assert [report["id"] for report in told] == [1]
    clock.now += 198
    player(hass, "playing", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE, media_content_id="queue:2")
    await settle(hass)
    assert [(report["id"], report.get("ended")) for report in told[1:]] == [(1, "finished"), (2, None)]
    # It stops at the end of the second song although it holds the third: after a moment that one is played directly.
    clock.now += 200
    player(hass, "idle", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE)
    await settle(hass)
    before = len(played)
    clock.now += speakers.STALLED + 1
    await settle(hass, speakers.STALLED + 1)
    assert [media(call) for call in played[before:]] == [("3", None)]

    # Beatera is gone while the list should be filled: the queue ends quietly.
    server.clear_requests()
    server.post(f"{API}/modes/4/queue", status=500)
    server.post(f"{API}/playback/report", status=500)
    player(hass, "playing", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE, media_content_id="queue:3")
    await settle(hass)
    clock.now += 200
    player(hass, "idle", Feature.PLAY_MEDIA | Feature.MEDIA_ENQUEUE)
    await settle(hass)
    clock.now += 100
    await settle(hass, 100)

    # Unloading the account ends what is still watched.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await settle(hass)
    assert not speakers.hub(hass).queues
