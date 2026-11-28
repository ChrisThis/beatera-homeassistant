"""Beatera on players that are not its own (Sonos, Chromecast, …).

Such a player only fetches addresses. A mode therefore runs here: the songs come from Beatera as
a list of addresses, the player gets the first ones, and while it plays the list is kept filled.
What was played is told to Beatera. Players differ a lot, so everything a player cannot do is
left out, and nothing a player does wrong may end up as an error in Home Assistant.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import time
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.const import ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES, EVENT_CALL_SERVICE
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .api import BeateraError
from .const import DOMAIN, SOURCE
from .people import person_of

if TYPE_CHECKING:
    from .coordinator import BeateraCoordinator

_LOGGER = logging.getLogger(__name__)

# Songs the player holds beyond the one it plays, and how many are asked from Beatera at once.
AHEAD = 2
BATCH = 10
# After a command of ours the player may show anything for a moment.
GRACE = 10.0
# How long what we handed over may take to show up.
EXPECTED = 60.0
# A song counts as played to its end when this little is missing.
END_SLACK = 15.0
# A player with a queue goes on by itself; when it does not, we do.
STALLED = 5.0
# Who asked a player to play something is remembered this long.
ACTOR_SECONDS = 30.0

PLAYING = "playing"
WAITING = ("paused", "buffering")
GONE = ("unavailable", "unknown")

PREFIX = f"media-source://{DOMAIN}/"

# Something that is not ours plays on the player.
TAKEN = -1
# The player still shows what played before our command.
NOT_YET = -2


def _now() -> float:
    return time.monotonic()


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def hub(hass: HomeAssistant) -> Speakers:
    found = hass.data.get(DOMAIN)
    if found is None:
        found = hass.data[DOMAIN] = Speakers(hass)
    return found


def _content(state: State | None) -> str | None:
    value = state.attributes.get("media_content_id") if state is not None else None
    return value if isinstance(value, str) and value else None


class Speakers:
    """All players that are not Beatera's and play something of Beatera."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.queues: dict[str, SpeakerQueue] = {}
        self._actors: dict[str, tuple[str | None, float]] = {}
        self._unsub: CALLBACK_TYPE | None = None

    @callback
    def listen(self) -> None:
        """Home Assistant does not say who asks when a player resolves an address; the call before it does."""
        if self._unsub is None:
            self._unsub = self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._called)

    @callback
    def _called(self, event: Event) -> None:
        data = event.data
        if data.get("domain") != "media_player" or data.get("service") != "play_media":
            return
        sent = data.get("service_data") or {}
        media = sent.get("media_content_id") or (sent.get("media") or {}).get("media_content_id")
        if not isinstance(media, str) or not media.startswith(PREFIX):
            return
        actor = (person_of(self.hass, event.context), _now())
        targets = sent.get(ATTR_ENTITY_ID) or []
        for target in [targets] if isinstance(targets, str) else targets:
            self._actors[target] = actor
        # Called for a room or a device: the newest call has to do.
        self._actors["*"] = actor

    def actor(self, entity_id: str | None) -> str | None:
        """The person who just asked this player to play."""
        found = self._actors.get(entity_id or "*") or self._actors.get("*")
        if found is None or _now() - found[1] > ACTOR_SECONDS:
            return None
        return found[0]

    def handed(self, slot: str, kind: str, key: str) -> dict[str, Any] | None:
        """A song a running queue handed to its player."""
        for queue in self.queues.values():
            if queue.slot == slot:
                return next((item for item in queue.items if item["kind"] == kind and str(item["id"]) == key), None)
        return None

    async def start(self, coordinator: BeateraCoordinator, mode: dict[str, Any], entity_id: str, *, person: str | None, context: Context | None,
                    volume: float | None, fade: int | None, shuffle: bool | None, busy: str | None) -> dict[str, Any]:
        """Starts a mode on a player that is not Beatera's; the answer says what became of it."""
        state = self.hass.states.get(entity_id)
        name = state.name if state is not None else entity_id
        queue = SpeakerQueue(self, coordinator, entity_id, mode=mode, person=person, context=context, shuffle=shuffle)
        result = await queue.start(volume, fade, busy)
        return {"player": entity_id, "name": name, "result": result}

    def adopt(self, coordinator: BeateraCoordinator, entity_id: str, item: dict[str, Any], person: str | None) -> None:
        """A single song somebody plays from the media browser: only watched, to tell Beatera about it."""
        queue = self.queues.get(entity_id)
        if queue is None or queue.closed or not queue.adopted or queue.person != person or queue.coordinator is not coordinator:
            if queue is not None:
                queue.end("replaced")
            queue = SpeakerQueue(self, coordinator, entity_id, mode=None, person=person, context=None, shuffle=None)
            self.queues[entity_id] = queue
            queue.watch()
        queue.expect(item)

    def close(self, coordinator: BeateraCoordinator) -> None:
        """The account is unloaded: nothing of it is watched any more."""
        for queue in [queue for queue in self.queues.values() if queue.coordinator is coordinator]:
            queue.end("closed")


class SpeakerQueue:
    """What Beatera plays on one player that is not its own."""

    def __init__(self, speakers: Speakers, coordinator: BeateraCoordinator, entity_id: str, *, mode: dict[str, Any] | None, person: str | None,
                 context: Context | None, shuffle: bool | None) -> None:
        self.hass = speakers.hass
        self.speakers = speakers
        self.coordinator = coordinator
        self.entity_id = entity_id
        self.mode = mode
        self.person = person
        self.adopted = mode is None
        self.slot = uuid.uuid4().hex[:10]
        self.items: list[dict[str, Any]] = []
        # How many of them the player was given, and which one it plays.
        self.sent = 0
        self.current: int | None = None
        self.more = False
        self.enqueue = False
        self.closed = False
        self._shuffle = shuffle
        self._context = context
        self._play: str | None = None
        self._played = 0.0
        self._since: float | None = None
        self._end_position: float | None = None
        self._ended: float | None = None
        self._commanded = 0.0
        self._expect: int | None = None
        self._before: str | None = None
        self._aliases: dict[str, int] = {}
        self._empty = 0
        self._appended = False
        self._dirty = False
        self._working = False
        self._fill_lock = asyncio.Lock()
        self._unsub: CALLBACK_TYPE | None = None
        self._later: CALLBACK_TYPE | None = None
        self._fade: asyncio.Task[None] | None = None
        self._volume: float | None = None

    # --- what the player is and can ---------------------------------------------------------

    def _state(self) -> State | None:
        return self.hass.states.get(self.entity_id)

    def _can(self, feature: MediaPlayerEntityFeature) -> bool:
        state = self._state()
        try:
            return bool(int(state.attributes.get(ATTR_SUPPORTED_FEATURES, 0)) & feature) if state is not None else False
        except (TypeError, ValueError):
            return False

    async def _call(self, service: str, **data: Any) -> bool:
        """A command to the player; whatever goes wrong there stays there."""
        try:
            async with asyncio.timeout(30):
                await self.hass.services.async_call("media_player", service, {ATTR_ENTITY_ID: self.entity_id, **data}, blocking=True, context=self._context)
        except Exception as err:  # noqa: BLE001 - players of every make; none of their errors may stop the queue
            _LOGGER.warning("Beatera: %s did not take %s: %s", self.entity_id, service, err)
            return False
        return True

    def _media_id(self, index: int) -> str:
        item = self.items[index]
        return f"{PREFIX}speaker/{self.slot}/{item['kind']}/{item['id']}"

    async def _give(self, index: int, how: str | None) -> bool:
        """Hands a song to the player: instead of what it has (replace), behind it (add), or simply played."""
        if how != "add":
            self._before = _content(self._state())
            self._expect = index
            self._commanded = _now()
        done = await self._call("play_media", media_content_id=self._media_id(index), media_content_type="music", **({"enqueue": how} if how else {}))
        if done:
            self.sent = max(self.sent, index + 1)
        return done

    # --- starting ---------------------------------------------------------------------------

    async def start(self, volume: float | None, fade: int | None, busy: str | None) -> str:
        """started, appended, kept, empty, unavailable, unsupported or failed."""
        state = self._state()
        if state is None or state.state in GONE:
            return "unavailable"
        if not self._can(MediaPlayerEntityFeature.PLAY_MEDIA):
            return "unsupported"
        answer = await self._fetch(first=True)
        if not self.items:
            return "empty"
        self.enqueue = self._can(MediaPlayerEntityFeature.MEDIA_ENQUEUE)
        busy = busy or answer.get("busy") or "replace"
        append = False
        if state.state == PLAYING:
            if busy == "keep" or (busy == "append" and not self.enqueue):
                return "kept"
            append = busy == "append"

        old = self.speakers.queues.get(self.entity_id)
        if old is not None:
            # Its volume is ours now; when appending, the player plays on what it has, but the old list is not filled any more.
            old._volume = None
            old.end("replaced")
        self.speakers.queues[self.entity_id] = self

        if append:
            if not await self._give(0, "add"):
                self._close()
                return "failed"
            # Until it is our turn the player shows what it played before.
            self._appended = True
            self.watch()
            return "appended"

        volume = answer.get("volume") if volume is None else volume
        fade = answer.get("fade") if fade is None else fade
        fading = bool(fade) and volume is not None and self._can(MediaPlayerEntityFeature.VOLUME_SET)
        if volume is not None and self._can(MediaPlayerEntityFeature.VOLUME_SET):
            await self._call("volume_set", volume_level=0.0 if fading else round(float(volume), 3))
        if not await self._give(0, "replace" if self.enqueue else None):
            if fading:
                await self._call("volume_set", volume_level=round(float(volume), 3))
            self._close()
            return "failed"
        self.watch()
        if fading:
            self._volume = float(volume)
            self._fade = self.coordinator.config_entry.async_create_background_task(self.hass, self._fade_in(float(volume), int(fade)), f"beatera fade {self.entity_id}")
        self._touch()
        return "started"

    async def _fade_in(self, volume: float, seconds: int) -> None:
        """From silence to the wanted volume, in steps the player takes one by one."""
        steps = max(1, min(seconds, 20))
        try:
            for step in range(1, steps + 1):
                await _sleep(seconds / steps)
                if self.closed:
                    break
                if not await self._call("volume_set", volume_level=round(volume * step / steps, 3)):
                    break
            else:
                self._volume = None
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.debug("Beatera: fading in on %s stopped", self.entity_id, exc_info=True)

    # --- songs from Beatera -----------------------------------------------------------------

    async def _fetch(self, first: bool = False) -> dict[str, Any]:
        """Asks Beatera for the next songs; the first time errors are for whoever started the mode."""
        state = self._state()
        answer = await self.coordinator.api.mode_queue(
            self.mode["id"], BATCH, [item["id"] for item in self.items], person=self.person, shuffle=self._shuffle,
            by="Home Assistant" if first else None, player=(state.name if state is not None else self.entity_id)[:120] if first else None,
        )
        new = [{**item, "kind": "radio" if item.get("type") == "radio" else "song"} for item in answer.get("items") or [] if item.get("url") and "id" in item]
        self.items += new
        self.more = bool(answer.get("more"))
        # Songs that are still being converted come later; a list that never gets anywhere is given up.
        self._empty = 0 if new else self._empty + 1
        if self._empty >= 3:
            self.more = False
        return answer

    async def _refetch(self) -> bool:
        before = len(self.items)
        try:
            await self._fetch()
        except BeateraError as err:
            _LOGGER.warning("Beatera: no more songs for %s: %s", self.entity_id, err)
            return False
        except Exception:
            _LOGGER.exception("Beatera: no more songs for %s", self.entity_id)
            return False
        return len(self.items) > before

    async def _fill(self) -> None:
        """Keeps a few songs ahead in the queue of the player."""
        if self.adopted or not self.enqueue:
            return
        async with self._fill_lock:
            while not self.closed and self.enqueue and self.sent - ((self.current or 0) + 1) < AHEAD:
                if self.sent >= len(self.items):
                    if not self.more or not await self._refetch():
                        break
                    continue
                if not await self._give(self.sent, "add"):
                    # It said it had a queue; from now on it gets one song at a time.
                    self.enqueue = False

    async def _next(self) -> None:
        """The player has nothing more of ours: the next song is played directly."""
        index = (self.current if self.current is not None else -1) + 1
        if index >= len(self.items) and self.more:
            await self._refetch()
        if index >= len(self.items) or self.closed:
            self._close()
            return
        # Whatever the player still held is replaced by this.
        self.sent = min(self.sent, index)
        if not await self._give(index, None):
            self._close()

    # --- watching the player ----------------------------------------------------------------

    def watch(self) -> None:
        if self._unsub is None and not self.closed:
            self._unsub = async_track_state_change_event(self.hass, [self.entity_id], self._changed)

    def expect(self, item: dict[str, Any]) -> None:
        """A song the player is about to play by itself (media browser)."""
        self.items.append({**item, "kind": "song"})
        self.sent = len(self.items)
        self._before = _content(self._state())
        self._expect = len(self.items) - 1
        self._commanded = _now()
        self._touch(GRACE + 1)

    @callback
    def _changed(self, event: Event) -> None:
        new: State | None = event.data.get("new_state")
        old: State | None = event.data.get("old_state")
        playing = new is not None and new.state == PLAYING
        if not playing and old is not None and old.state == PLAYING:
            self._end_position = self._position(old, new)
        self._tick(playing)
        self._touch()

    @staticmethod
    def _position(old: State, new: State | None) -> float | None:
        """Where the song was when the player stopped, as far as the player says."""
        position = old.attributes.get("media_position")
        at = old.attributes.get("media_position_updated_at")
        if not isinstance(position, (int, float)):
            return None
        if isinstance(at, str):
            try:
                at = datetime.fromisoformat(at)
            except ValueError:
                at = None
        if isinstance(at, datetime) and new is not None:
            try:
                return float(position) + max(0.0, (new.last_changed - at).total_seconds())
            except TypeError:
                return float(position)
        return float(position)

    def _tick(self, playing: bool) -> None:
        now = _now()
        if self._since is not None:
            self._played += now - self._since
        self._since = now if playing and self._play is not None else None

    @callback
    def _touch(self, delay: float | None = None) -> None:
        """Looks at the player again: now, or in a moment."""
        if self.closed:
            return
        if delay is not None:
            if self._later is not None:
                self._later()
            self._later = async_call_later(self.hass, delay, self._again)
            return
        self._dirty = True
        if not self._working:
            self._working = True
            self.coordinator.config_entry.async_create_background_task(self.hass, self._work(), f"beatera speaker {self.entity_id}")

    @callback
    def _again(self, _now: Any) -> None:
        self._later = None
        self._touch()

    async def _work(self) -> None:
        try:
            while self._dirty and not self.closed:
                self._dirty = False
                await self._look(self._state())
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("Beatera: watching %s failed; the queue is given up", self.entity_id)
            self._close()
        finally:
            self._working = False

    def _near_end(self) -> bool:
        """Whether the song that plays is (about) over."""
        if self.current is None:
            return False
        duration = self.items[self.current].get("duration")
        played = self._played + (_now() - self._since if self._since is not None else 0.0)
        if not duration:
            # A station has no end; a song of unknown length is believed once it played for a while.
            return self.items[self.current]["kind"] != "radio" and played >= 30
        limit = duration / 1000 - END_SLACK
        return played >= limit or (self._end_position is not None and self._end_position >= limit)

    def _identify(self, state: State) -> int | None:
        """Which of our songs the player shows: its number, TAKEN, NOT_YET, or None when it does not tell."""
        content = _content(state)
        title = state.attributes.get("media_title")
        order = sorted(range(len(self.items)), key=lambda index: (index < (self.current or 0), index))
        if content is not None:
            for index in order:
                address = str(self.items[index]["url"]).split("://", 1)[-1]
                if address in content or content == self._media_id(index):
                    return index
            if content in self._aliases:
                return self._aliases[content]
        if isinstance(title, str) and title.strip():
            wanted = title.strip().casefold()
            for index in order:
                if index < self.sent and str(self.items[index].get("title") or "").strip().casefold() == wanted:
                    return index
        if content is None:
            return None
        if self._appended:
            return NOT_YET
        # It shows something we do not know. Some players name what they play in their own way.
        if self._expect is not None and _now() - self._commanded < EXPECTED:
            if content == self._before:
                return NOT_YET
            self._aliases[content] = self._expect
            return self._expect
        if self.current is not None and self.current + 1 < self.sent and self._near_end():
            self._aliases[content] = self.current + 1
            return self.current + 1
        return TAKEN

    async def _look(self, state: State | None) -> None:
        if self.closed or state is None or state.state in GONE:
            return
        now = _now()
        fresh = now - self._commanded < GRACE
        if state.state == PLAYING:
            found = self._identify(state)
            if found == TAKEN:
                self.end("replaced")
                return
            if found == NOT_YET:
                if not self._appended:
                    self._touch(GRACE)
                return
            if found is None:
                # It does not tell: what we handed over last, otherwise what played before.
                found = self._expect if self._expect is not None else (self.current if self.current is not None else 0)
            if found != self.current or self._play is None:
                self._finish("finished" if self._near_end() else "next")
                self._begin(found)
            await self._fill()
            return
        if state.state in WAITING:
            return
        # Idle, off, standby: nothing plays.
        if fresh:
            self._touch(GRACE)
            return
        waiting = self._expect is not None and now - self._commanded < EXPECTED
        if self.current is None:
            # Slow players take their time; otherwise it never started.
            if waiting:
                self._touch(GRACE)
            else:
                self._close()
            return
        if self._ended is None:
            if not self._near_end():
                self.end("stopped")
                return
            self._finish("finished")
            self._ended = now
        if self.adopted:
            if self.current + 1 >= len(self.items):
                self._close()
            return
        if self._expect is not None:
            # The next song was handed over already; it comes, or the player does not want it.
            if waiting:
                self._touch(GRACE)
            else:
                self._close()
            return
        if self.enqueue and self.current + 1 < self.sent and now - self._ended < STALLED:
            # The player has the next song and usually goes on by itself.
            self._touch(STALLED)
            return
        await self._next()

    # --- telling Beatera --------------------------------------------------------------------

    def _begin(self, index: int) -> None:
        self.current = index
        self._expect = None
        self._appended = False
        self._ended = None
        self._end_position = None
        self._played = 0.0
        self._since = _now()
        self._play = str(uuid.uuid4())
        self._report(None)

    def _finish(self, reason: str) -> None:
        if self._play is None:
            return
        self._tick(False)
        self._report(reason)
        self._play = None

    def _report(self, ended: str | None) -> None:
        item = self.items[self.current]
        state = self._state()
        duration = item.get("duration")
        played = int(self._played * 1000)
        if duration:
            played = min(played, int(duration))
        body = {
            "play": self._play, "type": "radio" if item["kind"] == "radio" else "recording", "id": item["id"], "position": played, "played": played, "duration": duration,
            "ended": ended, "source": SOURCE, "device": (state.name if state is not None else self.entity_id)[:120], "person": self.person,
        }
        self.coordinator.config_entry.async_create_background_task(self.hass, self._send(body), f"beatera report {self.entity_id}")

    async def _send(self, body: dict[str, Any]) -> None:
        try:
            await self.coordinator.api.report(body)
        except BeateraError as err:
            _LOGGER.debug("Beatera: a play on %s could not be reported: %s", self.entity_id, err)
        except Exception:
            _LOGGER.debug("Beatera: a play on %s could not be reported", self.entity_id, exc_info=True)

    # --- the end ----------------------------------------------------------------------------

    @callback
    def end(self, reason: str) -> None:
        """Somebody else has the player now, it was stopped, or the account is unloaded."""
        if self.closed:
            return
        self._finish(reason)
        self._close()

    @callback
    def _close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for cancel in (self._unsub, self._later):
            if cancel is not None:
                cancel()
        self._unsub = self._later = None
        if self._fade is not None and not self._fade.done():
            self._fade.cancel()
            if self._volume is not None:
                # Not left half way: the wanted volume at once.
                self.coordinator.config_entry.async_create_background_task(self.hass, self._call("volume_set", volume_level=round(self._volume, 3)), f"beatera volume {self.entity_id}")
        if self.speakers.queues.get(self.entity_id) is self:
            del self.speakers.queues[self.entity_id]

