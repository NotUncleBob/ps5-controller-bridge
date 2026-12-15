"""Configure an already running PS5Upload AVA1 helper for PS5 Connect."""

from secrets import token_bytes

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from . import DOMAIN
from .api import EngineError
from .ava_wire import PairingError, Session, address


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _pending = None
    _entry = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()

    def async_remove(self):
        if self._pending:
            self._pending.close()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            console = user_input["console"].strip()
            try:
                address(console)
                await self.async_set_unique_id(f"ava1|{console}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"PS5 Connect · {console}",
                    data={"transport": "ava1", "console": console},
                    options={"show_panel": True})
            except ValueError:
                errors["base"] = "invalid_input"
        return self.async_show_form(
            step_id="user", errors=errors,
            data_schema=vol.Schema({vol.Required("console"): str}),
        )

    async def async_step_reconfigure(self, user_input=None):
        self._entry = self._get_reconfigure_entry()
        console = self._entry.data["console"]
        if user_input is None:
            return self.async_show_form(
                step_id="reconfigure", data_schema=vol.Schema({}),
                description_placeholders={"console": console})
        return await self._begin_ava(console)

    async def _begin_ava(self, console):
        self._pending = Session(console, token_bytes(32))
        try:
            await self._pending.start()
        except PairingError:
            return self.async_abort(reason="pairing_closed")
        except (EngineError, ValueError):
            return self.async_abort(reason="cannot_connect")
        if self._pending.paired:
            return await self._finish_ava()
        return await self.async_step_pair()

    async def async_step_pair(self, user_input=None):
        if user_input is None:
            return self.async_show_form(
                step_id="pair", data_schema=vol.Schema({
                    vol.Required("code"): vol.All(str, vol.Match(r"^[0-9]{6}$"))
                }))
        try:
            await self._pending.pair(user_input["code"])
        except EngineError:
            return self.async_abort(reason="pairing_failed")
        return await self._finish_ava()

    async def _finish_ava(self):
        conn = self._pending
        try:
            await conn.rpc(1)
        except EngineError:
            return self.async_abort(reason="cannot_connect")
        finally:
            conn.close()
        data = {"transport": "ava1", "identity": conn.identity.hex(),
                "peer": conn.peer.hex(), "console": conn.console}
        if self._entry:
            return self.async_update_reload_and_abort(
                self._entry, data=data, unique_id=f"ava1|{conn.console}")
        return self.async_create_entry(
            title=f"PS5 Connect · {conn.console}", data=data,
            options={"show_panel": True})


class OptionsFlow(config_entries.OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input})
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema({
                vol.Required("show_panel", default=self.config_entry.options.get(
                    "show_panel", True)): bool,
            }))
