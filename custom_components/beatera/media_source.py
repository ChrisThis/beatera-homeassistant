"""Music from Beatera on every other player of Home Assistant (Sonos, Chromecast, …).

These players fetch a single address, so only songs are offered: the file itself, or a
smaller copy when the original is something they rarely understand.
"""

from __future__ import annotations

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import BrowseMediaSource, MediaSource, MediaSourceItem, PlayMedia, Unresolvable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .api import BeateraError
from .const import DOMAIN
from .speakers import hub


def mime_of(prepared: dict[str, Any]) -> str:
    """What kind of sound the address of a song delivers."""
    if prepared.get("mode") != "direct":
        # Converted: lossless stays FLAC, everything else becomes AAC.
        return "audio/flac" if prepared.get("lossless") else "audio/mp4"
    codec = str(prepared.get("codec") or "")
    if codec.startswith("pcm"):
        return "audio/wav"
    return {"mp3": "audio/mpeg", "flac": "audio/flac", "aac": "audio/mp4"}.get(codec, "audio/flac" if prepared.get("lossless") else "audio/mpeg")


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    return BeateraSource(hass)


class BeateraSource(MediaSource):
    name = "Beatera"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _coordinator(self):
        entries = [entry for entry in self.hass.config_entries.async_entries(DOMAIN) if getattr(entry, "runtime_data", None) is not None]
        if not entries:
            raise BrowseError("Beatera is not set up")
        return entries[0].runtime_data

    def _api(self):
        return self._coordinator().api

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        kind, _, key = item.identifier.partition("/")
        speakers = hub(self.hass)
        if kind == "speaker":
            # A song of a mode that runs on this player; its address came with the list.
            handed = speakers.handed(*key.split("/", 2)) if key.count("/") == 2 else None
            if handed is None:
                raise Unresolvable(f"No longer in a queue: {item.identifier}")
            return PlayMedia(handed["url"], handed.get("mime") or "audio/mpeg")
        if kind != "song" or not key.isdigit():
            raise Unresolvable(f"Not a song: {item.identifier}")
        coordinator = self._coordinator()
        api = coordinator.api
        target = getattr(item, "target_media_player", None)
        # Whoever just asked the player to play; Beatera counts it for the user assigned to that person.
        person = speakers.actor(target)
        try:
            prepared = await api.prepare("recording", int(key), person)
        except BeateraError as err:
            raise Unresolvable(str(err)) from err
        url = api.absolute(prepared["url"])
        if target and self.hass.states.get(target) is not None:
            entity = er.async_get(self.hass).async_get(target)
            if entity is None or entity.platform != DOMAIN:
                # Watched, so that Beatera hears what was played on the speaker.
                speakers.adopt(coordinator, target, {"id": int(key), "type": "recording", "url": url, "duration": prepared.get("duration"), "title": None}, person)
        return PlayMedia(url, mime_of(prepared))

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        api = self._api()
        kind, _, key = (item.identifier or "").partition("/")
        try:
            if kind == "album" and key.isdigit():
                data = await api.page(f"/albums/{key}")
                tracks = [track for disc in data.get("discs", []) for track in disc.get("tracks", [])]
                return self._folder(f"album/{key}", data.get("title") or "Album", MediaClass.ALBUM, [
                    BrowseMediaSource(domain=DOMAIN, identifier=f"song/{track['recordingId']}", media_class=MediaClass.TRACK, media_content_type=MediaType.MUSIC,
                                      title=f"{track.get('number') or ''} {track.get('title')}".strip(), can_play=True, can_expand=False)
                    for track in tracks
                ])
            data = await api.page("/music/albums", {"sort": "recent"})
        except BeateraError as err:
            raise BrowseError(str(err)) from err
        return self._folder("", "Beatera", MediaClass.DIRECTORY, [
            BrowseMediaSource(domain=DOMAIN, identifier=f"album/{album['id']}", media_class=MediaClass.ALBUM, media_content_type=MediaType.ALBUM,
                              title=" – ".join(filter(None, [album.get("subtitle"), album.get("title")])), can_play=False, can_expand=True,
                              thumbnail=api.absolute((album.get("image") or {}).get("small")))
            for album in (data.get("items") or {}).get("data", [])[:200]
        ])

    @staticmethod
    def _folder(identifier: str, title: str, media_class: str, children: list[BrowseMediaSource]) -> BrowseMediaSource:
        return BrowseMediaSource(domain=DOMAIN, identifier=identifier, media_class=media_class, media_content_type=MediaType.MUSIC, title=title,
                                 can_play=False, can_expand=True, children=children, children_media_class=MediaClass.TRACK if media_class == MediaClass.ALBUM else MediaClass.ALBUM)
