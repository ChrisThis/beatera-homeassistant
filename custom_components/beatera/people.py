"""Who is acting: the person of Home Assistant behind a call."""

from __future__ import annotations

from homeassistant.core import Context, HomeAssistant


def person_of(hass: HomeAssistant, context: Context | None) -> str | None:
    """The person whose user made the call; automations and scripts without a user have none."""
    user_id = getattr(context, "user_id", None)
    if not user_id:
        return None
    for state in hass.states.async_all("person"):
        if state.attributes.get("user_id") == user_id:
            return state.entity_id
    return None


def people(hass: HomeAssistant) -> dict[str, str]:
    """All persons of Home Assistant: entity id → name."""
    return {state.entity_id: state.name for state in sorted(hass.states.async_all("person"), key=lambda state: state.entity_id)}
