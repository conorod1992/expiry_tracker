"""Authenticated WebSocket API for the management panel."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import (
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .calculations import renewal_preview
from .compat import vol
from .const import (
    CONF_ASSIST_READ,
    CONF_ASSIST_WRITE,
    CONF_DEFAULT_URGENT_DAYS,
    CONF_DEFAULT_WARNING_THRESHOLDS,
    CONF_USE_REMINDERS,
    DEFAULT_ASSIST_READ,
    DEFAULT_ASSIST_WRITE,
    MAX_LIST_LIMIT,
    RENEWAL_REQUESTED_EVENT,
    SIGNAL_UPDATED,
)
from .helpers import creation_payload, decorate, get_entry, get_manager, local_today
from .llm import authorized
from .models import ItemNotFoundError, RevisionConflict
from .notifications import async_test_notification, native_status
from .panel_data import categories, page
from .reminders import ReminderBackend, reminders_available
from .schema import CREATE_FIELDS, UPDATE_FIELDS

_IDENTITY: dict[Any, Any] = {
    vol.Required("item_id"): str,
    vol.Optional("expected_revision"): vol.All(int, vol.Range(min=1)),
}
_RENEWAL: dict[Any, Any] = {
    **_IDENTITY,
    vol.Optional("new_expiry_date"): str,
    vol.Optional("new_actionable_from"): str,
}
_UPDATE_KEYS = {str(key.schema) for key in UPDATE_FIELDS}
_PANEL_OPTION_KEYS = (
    CONF_DEFAULT_WARNING_THRESHOLDS,
    CONF_DEFAULT_URGENT_DAYS,
    CONF_USE_REMINDERS,
)


def _panel_options(hass: HomeAssistant) -> dict[str, Any]:
    """Return only options required by the non-admin management panel."""
    options = get_entry(hass).options
    return {key: options[key] for key in _PANEL_OPTION_KEYS if key in options}


def _send_error(connection: ActiveConnection, msg_id: int, err: Exception) -> None:
    if isinstance(err, ItemNotFoundError):
        connection.send_error(msg_id, "not_found", "This item is no longer available.")
    elif isinstance(err, RevisionConflict):
        connection.send_error(msg_id, "conflict", str(err))
    elif isinstance(err, HomeAssistantError):
        connection.send_error(msg_id, "unavailable", str(err))
    else:
        connection.send_error(msg_id, "invalid_format", str(err))


def _admin(connection: ActiveConnection) -> bool:
    return bool(connection.user and connection.user.is_admin)


def _date(msg: dict[str, Any], key: str) -> date | None:
    return date.fromisoformat(msg[key]) if msg.get(key) else None


@websocket_command(
    {
        "type": "expiry_tracker/list",
        vol.Optional("search"): str,
        vol.Optional("category"): str,
        vol.Optional("status"): str,
        vol.Optional("actionable_only", default=False): bool,
        vol.Optional("important_only", default=False): bool,
        vol.Optional("enabled"): bool,
        vol.Optional("closed", default=False): bool,
        vol.Optional("sort", default="expiry"): vol.In(["expiry", "name", "status", "actionable"]),
        vol.Optional("direction", default="asc"): vol.In(["asc", "desc"]),
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=MAX_LIST_LIMIT)),
    }
)
@callback
def websocket_list(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(
        msg["id"],
        page(get_manager(hass).list_items(), local_today(), msg, admin=_admin(connection)),
    )


@websocket_command({"type": "expiry_tracker/get", vol.Required("item_id"): str})
@callback
def websocket_get(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        connection.send_result(
            msg["id"],
            decorate(get_manager(hass).get_item(msg["item_id"]), private=_admin(connection)),
        )
    except ItemNotFoundError as err:
        _send_error(connection, msg["id"], err)


@websocket_command({"type": "expiry_tracker/create", **CREATE_FIELDS})
@require_admin
@async_response
async def websocket_create(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    try:
        data = {key: value for key, value in msg.items() if key not in {"id", "type"}}
        item = await get_manager(hass).async_create_item(creation_payload(hass, data))
        connection.send_result(msg["id"], decorate(item))
    except (ValueError, HomeAssistantError) as err:
        _send_error(connection, msg["id"], err)


@websocket_command({"type": "expiry_tracker/update", **_IDENTITY, **UPDATE_FIELDS})
@require_admin
@async_response
async def websocket_update(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    try:
        item = await get_manager(hass).async_update_item(
            msg["item_id"],
            {key: value for key, value in msg.items() if key in _UPDATE_KEYS},
            expected_revision=msg.get("expected_revision"),
        )
        connection.send_result(msg["id"], decorate(item))
    except (ValueError, HomeAssistantError, ItemNotFoundError) as err:
        _send_error(connection, msg["id"], err)


async def _workflow(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], action: str
) -> None:
    try:
        manager = get_manager(hass)
        key = msg["item_id"]
        revision = msg.get("expected_revision")
        if action == "delete":
            await manager.async_delete_item(key, expected_revision=revision)
            connection.send_result(msg["id"], {"deleted": True, "item_id": key})
            return
        if action in ("renew", "complete"):
            method = manager.async_renew if action == "renew" else manager.async_complete
            item = await method(
                key,
                _date(msg, "new_expiry_date"),
                new_actionable_from=_date(msg, "new_actionable_from"),
                expected_revision=revision,
            )
        elif action == "close":
            item = await manager.async_close(key, msg.get("reason"), expected_revision=revision)
        elif action == "reopen":
            item = await manager.async_reopen(key, expected_revision=revision)
        else:
            item = await manager.async_acknowledge(
                key, msg.get("acknowledged", True), msg.get("stage"), expected_revision=revision
            )
        connection.send_result(msg["id"], decorate(item))
    except (ItemNotFoundError, HomeAssistantError, ValueError) as err:
        _send_error(connection, msg["id"], err)


@websocket_command({"type": "expiry_tracker/delete", **_IDENTITY})
@require_admin
@async_response
async def websocket_delete(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "delete")


@websocket_command(
    {
        "type": "expiry_tracker/renew",
        **_RENEWAL,
    }
)
@require_admin
@async_response
async def websocket_renew(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "renew")


@websocket_command(
    {
        "type": "expiry_tracker/close",
        **_IDENTITY,
        vol.Optional("reason"): str,
    }
)
@require_admin
@async_response
async def websocket_close(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "close")


@websocket_command({"type": "expiry_tracker/reopen", **_IDENTITY})
@require_admin
@async_response
async def websocket_reopen(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "reopen")


@websocket_command(
    {
        "type": "expiry_tracker/acknowledge",
        **_IDENTITY,
        vol.Optional("acknowledged", default=True): bool,
        vol.Optional("stage"): vol.In(["actionable", "urgent", "expiry"]),
    }
)
@require_admin
@async_response
async def websocket_acknowledge(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "acknowledge")


@websocket_command({"type": "expiry_tracker/complete", **_RENEWAL})
@require_admin
@async_response
async def websocket_complete(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    await _workflow(hass, connection, msg, "complete")


@websocket_command({"type": "expiry_tracker/preview_renewal", **_RENEWAL})
@require_admin
@callback
def websocket_preview(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    try:
        record = get_manager(hass).get_item(msg["item_id"])
        if msg.get("expected_revision", record.revision) != record.revision:
            raise RevisionConflict("The item has changed. Reopen it before renewing.")
        if not record.requires_action:
            raise ValueError("This item only tracks an expiry")
        result = renewal_preview(
            record, local_today(), _date(msg, "new_expiry_date"), _date(msg, "new_actionable_from")
        )
        connection.send_result(msg["id"], result)
    except (ItemNotFoundError, ValueError, HomeAssistantError) as err:
        _send_error(connection, msg["id"], err)


@websocket_command({"type": "expiry_tracker/subscribe"})
@callback
def websocket_subscribe(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """No record contents in broadcasts. Refresh only clean views."""

    @callback
    def changed() -> None:
        connection.send_event(msg["id"], {"type": "changed"})

    @callback
    def requested(event: Event[Any]) -> None:
        if _admin(connection) and (item_id := event.data.get("item_id")):
            connection.send_event(msg["id"], {"type": "renew", "item_id": item_id})

    unsub = async_dispatcher_connect(hass, SIGNAL_UPDATED, changed)
    stop = hass.bus.async_listen(RENEWAL_REQUESTED_EVENT, requested)

    @callback
    def remove() -> None:
        unsub()
        stop()

    connection.subscriptions[msg["id"]] = remove
    connection.send_result(msg["id"])


@websocket_command({"type": "expiry_tracker/test_notification"})
@require_admin
@async_response
async def websocket_test(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    try:
        await async_test_notification(hass)
        connection.send_result(msg["id"], {"sent": True})
    except (ValueError, HomeAssistantError) as err:
        _send_error(connection, msg["id"], err)


@websocket_command(
    {
        "type": "expiry_tracker/proposal",
        vol.Required("confirmation_id"): str,
        vol.Required("action"): vol.In(["review", "approve", "cancel"]),
    }
)
@require_admin
@async_response
async def websocket_proposal(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Let the originating admin confirm a specific preview outside the agent."""
    assert connection.user
    uid = connection.user.id
    token = msg["confirmation_id"]
    runtime = await authorized(hass, uid, write=True)
    changes = runtime.pending
    try:
        if msg["action"] == "review":
            result = changes.lookup(token, uid).response(token, local_today(), panel=True)
        elif msg["action"] == "approve":
            result = await changes.confirm(hass, token, uid)
        else:
            changes.cancel(token, uid)
            result = {"cancelled": True}
        connection.send_result(msg["id"], result)
    except (ValueError, ItemNotFoundError, HomeAssistantError) as err:
        _send_error(connection, msg["id"], err)


@websocket_command({"type": "expiry_tracker/settings"})
@callback
def websocket_settings(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    entry = get_entry(hass)
    manager = entry.runtime_data
    backend = hass.data.get("expiry_tracker_reminders_backend")
    available = reminders_available(hass)
    active = bool(available and hass.data.get("expiry_tracker_reminders_active"))
    failed = len(backend.failed_ids) if isinstance(backend, ReminderBackend) else 0
    cleanup = bool(isinstance(backend, ReminderBackend) and backend.cleanup_pending)
    read = entry.options.get(CONF_ASSIST_READ, DEFAULT_ASSIST_READ)
    connection.send_result(
        msg["id"],
        {
            "today": local_today().isoformat(),
            "timezone": hass.config.time_zone,
            "categories": categories(manager.list_items()),
            "options": _panel_options(hass),
            "is_admin": _admin(connection),
            "capabilities": {
                "llm_read": read,
                "llm_mutation": bool(
                    _admin(connection)
                    and read
                    and entry.options.get(CONF_ASSIST_WRITE, DEFAULT_ASSIST_WRITE)
                ),
                "reminders_available": available,
                "reminders_active": active,
                "reminders_failed": failed,
                "cleanup_pending": cleanup,
                "delivery_backend": "reminders" if active else "native",
                "native_status": native_status(hass),
                "storage_error": manager.storage_error,
            },
        },
    )


@websocket_command(
    {"type": "expiry_tracker/update_delivery", vol.Required(CONF_USE_REMINDERS): bool}
)
@require_admin
@async_response
async def websocket_update_delivery(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Update the existing delivery option and let its update listener reload us."""
    use_reminders = msg[CONF_USE_REMINDERS]
    if use_reminders and not reminders_available(hass):
        connection.send_error(msg["id"], "not_supported", "Reminders delivery is unavailable")
        return
    entry = get_entry(hass)
    options = {**entry.options, CONF_USE_REMINDERS: use_reminders}
    hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(
        msg["id"],
        {
            "options": _panel_options(hass),
            "updated": True,
        },
    )


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    for command in (
        websocket_list,
        websocket_get,
        websocket_create,
        websocket_update,
        websocket_delete,
        websocket_renew,
        websocket_complete,
        websocket_preview,
        websocket_subscribe,
        websocket_test,
        websocket_proposal,
        websocket_close,
        websocket_reopen,
        websocket_acknowledge,
        websocket_settings,
        websocket_update_delivery,
    ):
        websocket_api.async_register_command(hass, command)
