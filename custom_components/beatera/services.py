"""Actions of the integration: start a mode, pause everything."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .api import BeateraError
from .const import DOMAIN
from .coordinator import BeateraCoordinator
from .people import person_of
from .speakers import hub

START_MODE = "start_mode"
PAUSE_ALL = "pause_all"

START_SCHEMA = vol.Schema({
    vol.Required("mode"): cv.string,
    vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
    vol.Optional("volume"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional("shuffle"): cv.boolean,
    vol.Optional("fade"): vol.All(vol.Coerce(int), vol.Range(min=0, max=60)),
    vol.Optional("when_playing"): vol.In(["replace", "append", "keep"]),
    # For whom it plays on other speakers, when the call itself has no user (automations).
    vol.Optional("person"): vol.Any(None, "", cv.entity_domain("person")),
})
PAUSE_SCHEMA = vol.Schema({vol.Optional(ATTR_ENTITY_ID): cv.entity_ids})


def _coordinators(hass: HomeAssistant) -> list[BeateraCoordinator]:
    return [entry.runtime_data for entry in hass.config_entries.async_entries(DOMAIN) if entry.state is ConfigEntryState.LOADED]


def _players(hass: HomeAssistant, entity_ids: list[str], others: bool = False) -> tuple[dict[str, list[str]], list[str]]:
    """Beatera players by the entry they belong to, and (where allowed) the players of other makes."""
    registry = er.async_get(hass)
    found: dict[str, list[str]] = {}
    foreign: list[str] = []
    for entity_id in entity_ids:
        entity = registry.async_get(entity_id)
        if entity is not None and entity.platform == DOMAIN and entity.domain == "media_player" and entity.config_entry_id is not None:
            found.setdefault(entity.config_entry_id, []).append(entity.unique_id.removeprefix(f"{entity.config_entry_id}-"))
        elif others and entity_id.startswith("media_player."):
            if entity_id not in foreign:
                foreign.append(entity_id)
        else:
            raise ServiceValidationError(f"{entity_id} is not a Beatera player" if not others else f"{entity_id} is not a media player")
    return found, foreign


async def async_start_mode(hass: HomeAssistant, coordinator: BeateraCoordinator, mode: dict[str, Any], entity_ids: list[str], context: Context | None,
                           *, person: str | None = None, volume: float | None = None, shuffle: bool | None = None, fade: int | None = None, busy: str | None = None) -> list[dict[str, Any]]:
    """Starts a mode: on Beatera's own players through Beatera, on every other player from here."""
    own, foreign = _players(hass, entity_ids, others=True)
    person = person or person_of(hass, context)
    results: list[dict[str, Any]] = []
    try:
        # Without any player Beatera chooses: those of the mode, otherwise the one used last.
        if not entity_ids or own:
            results += await coordinator.api.start_mode(
                mode["id"], own.get(coordinator.config_entry.entry_id), shuffle=shuffle, volume=volume, fade=fade, busy=busy, by="Home Assistant", person=person,
            )
        for entity_id in foreign:
            results.append(await hub(hass).start(coordinator, mode, entity_id, person=person, context=context, volume=volume, fade=fade, shuffle=shuffle, busy=busy))
    except BeateraError as err:
        raise HomeAssistantError(f"Beatera: {err}") from err
    await coordinator.async_request_refresh()
    return results


def async_setup_services(hass: HomeAssistant) -> None:
    async def start_mode(call: ServiceCall) -> ServiceResponse:
        entity_ids = call.data.get(ATTR_ENTITY_ID) or []
        own, _ = _players(hass, entity_ids, others=True)
        candidates = [c for c in _coordinators(hass) if not own or c.config_entry.entry_id in own]
        found = next(((c, m) for c in candidates if (m := c.mode(call.data["mode"])) is not None), None)
        if found is None:
            raise ServiceValidationError(f"Beatera knows no mode {call.data['mode']}")
        coordinator, mode = found
        volume = call.data.get("volume")
        results = await async_start_mode(
            hass, coordinator, mode, entity_ids, call.context, person=call.data.get("person") or None,
            shuffle=call.data.get("shuffle"), volume=None if volume is None else volume / 100, fade=call.data.get("fade"), busy=call.data.get("when_playing"),
        )
        return {"results": results}

    async def pause_all(call: ServiceCall) -> ServiceResponse:
        players, _ = _players(hass, call.data.get(ATTR_ENTITY_ID) or [])
        paused: list[str] = []
        for coordinator in _coordinators(hass):
            wanted = players.get(coordinator.config_entry.entry_id)
            if players and not wanted:
                continue
            try:
                paused += await coordinator.api.pause_all(wanted)
            except BeateraError as err:
                raise HomeAssistantError(f"Beatera: {err}") from err
            await coordinator.async_request_refresh()
        return {"paused": paused}

    hass.services.async_register(DOMAIN, START_MODE, start_mode, schema=START_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, PAUSE_ALL, pause_all, schema=PAUSE_SCHEMA, supports_response=SupportsResponse.OPTIONAL)
