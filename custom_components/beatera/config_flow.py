"""Setting up: the address of Beatera and a pairing code (or a key) from its profile page."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig, SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .api import BeateraApi, BeateraAuthError, BeateraError
from .const import CONF_MODE_PLAYERS, CONF_TOKEN, DOMAIN
from .people import people

# In the list of users: this person stands for nobody.
NOBODY = "0"

# XXXX-XXXX from the profile; keys look like "12|abc…".
CODE = re.compile(r"^[A-Za-z0-9]{4}[- ]?[A-Za-z0-9]{4}$")


class BeateraConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry for each Beatera account."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> BeateraOptionsFlow:
        return BeateraOptionsFlow()

    async def _token(self, url: str, value: str) -> tuple[str | None, str | None]:
        """A pairing code becomes a token of its own; a key stays as it is."""
        value = value.strip()
        if not CODE.match(value):
            return value, None
        try:
            answer = await BeateraApi(async_get_clientsession(self.hass), url, "").pair(value, self.hass.config.location_name or "")
        except BeateraAuthError:
            return None, "invalid_code"
        except BeateraError:
            return None, "cannot_connect"
        return answer["token"], None

    async def _check(self, url: str, token: str) -> tuple[dict[str, Any] | None, str | None]:
        try:
            me = await BeateraApi(async_get_clientsession(self.hass), url, token).me()
        except BeateraAuthError:
            return None, "invalid_auth"
        except BeateraError:
            return None, "cannot_connect"
        if not {"read", "play"} <= set(me.get("scopes") or []):
            return None, "missing_rights"
        return me, None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_URL].strip().rstrip("/")
            if urlparse(url).scheme not in ("http", "https"):
                errors[CONF_URL] = "invalid_url"
            else:
                token, error = await self._token(url, user_input[CONF_TOKEN])
                me = None
                if token:
                    me, error = await self._check(url, token)
                if error:
                    errors["base"] = error
                else:
                    await self.async_set_unique_id(f"{urlparse(url).netloc}-{me['user']['id']}")
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=f"Beatera ({me['user']['name']})", data={CONF_URL: url, CONF_TOKEN: token})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_URL, default=(user_input or {}).get(CONF_URL, "https://")): str, vol.Required(CONF_TOKEN): str}),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A new key when the old one was revoked."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            token, error = await self._token(entry.data[CONF_URL], user_input[CONF_TOKEN])
            if token:
                _, error = await self._check(entry.data[CONF_URL], token)
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_TOKEN: token})
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({vol.Required(CONF_TOKEN): str}), errors=errors)


class BeateraOptionsFlow(OptionsFlow):
    """Who is who (persons of Home Assistant and users of Beatera), and where the buttons of the modes play."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["persons", "modes"])

    def _coordinator(self):
        return getattr(self.config_entry, "runtime_data", None)

    async def async_step_persons(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Beatera keeps the list; here it is edited with the persons Home Assistant knows."""
        coordinator = self._coordinator()
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        known = people(self.hass)
        if not known:
            return self.async_abort(reason="no_persons")
        try:
            saved = await coordinator.api.persons()
        except BeateraError:
            return self.async_abort(reason="cannot_connect")
        users = {str(user["id"]): user["name"] for user in saved.get("users") or []}
        assigned = {row["person"]: row for row in saved.get("persons") or []}
        fields = {f"{name} ({entity_id})": entity_id for entity_id, name in known.items()}
        errors: dict[str, str] = {}
        if user_input is not None:
            rows = [
                {"person": entity_id, "name": known[entity_id], "user": int(user_input[field]) if user_input.get(field, NOBODY) in users else None}
                for field, entity_id in fields.items()
            ]
            # Persons entered in Beatera that this Home Assistant does not know stay as they are.
            rows += [{"person": row["person"], "name": row.get("name"), "user": row.get("user")} for person, row in assigned.items() if person not in known]
            try:
                await coordinator.api.save_persons(rows)
            except BeateraError:
                errors["base"] = "cannot_save"
            else:
                return self.async_create_entry(data=dict(self.config_entry.options))
        choices = SelectSelector(SelectSelectorConfig(
            options=[{"value": NOBODY, "label": "–"}, *({"value": key, "label": name} for key, name in users.items())], mode=SelectSelectorMode.DROPDOWN,
        ))
        schema = vol.Schema({
            vol.Required(field, default=str((assigned.get(entity_id) or {}).get("user") or NOBODY) if str((assigned.get(entity_id) or {}).get("user") or NOBODY) in users else NOBODY): choices
            for field, entity_id in fields.items()
        })
        return self.async_show_form(step_id="persons", data_schema=schema, errors=errors)

    async def async_step_modes(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """On which players the button of each mode starts it; empty leaves it to Beatera."""
        coordinator = self._coordinator()
        if coordinator is None or coordinator.data is None:
            return self.async_abort(reason="not_loaded")
        modes = coordinator.data.modes
        if not modes:
            return self.async_abort(reason="no_modes")
        names = [mode["name"] for mode in modes.values()]
        fields = {(mode["name"] if names.count(mode["name"]) == 1 else f"{mode['name']} ({key})"): str(key) for key, mode in modes.items()}
        current = self.config_entry.options.get(CONF_MODE_PLAYERS) or {}
        if user_input is not None:
            chosen = {key: list(user_input.get(field) or []) for field, key in fields.items()}
            return self.async_create_entry(data={**self.config_entry.options, CONF_MODE_PLAYERS: {key: players for key, players in chosen.items() if players}})
        players = EntitySelector(EntitySelectorConfig(domain="media_player", multiple=True))
        schema = vol.Schema({vol.Optional(field, description={"suggested_value": current.get(key) or []}): players for field, key in fields.items()})
        return self.async_show_form(step_id="modes", data_schema=schema)
