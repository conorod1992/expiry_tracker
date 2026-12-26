"""Structured Home Assistant actions with response data."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from datetime import timedelta
from functools import wraps
from typing import Any, NoReturn

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv

from .compat import vol
from .helpers import creation_payload, decorate, get_manager, local_today, parse_date
from .models import ItemNotFoundError, ItemValidationError
from .schema import CREATE_FIELDS, UPDATE_FIELDS

DOMAIN = "expiry_tracker"
MUTATIONS = (
    "create_item",
    "update_item",
    "delete_item",
    "renew_item",
    "complete_item",
    "close_item",
    "reopen_item",
    "acknowledge_item",
    "reset_acknowledgement",
)
QUERIES = (
    "search_items",
    "get_upcoming",
    "get_actionable",
    "get_urgent",
    "get_expired",
    "get_between",
)
_UPDATE_KEYS = {str(key.schema) for key in UPDATE_FIELDS}
_ServiceHandler = Callable[[ServiceCall], Coroutine[Any, Any, dict[str, Any]]]


def _error(err: Exception) -> NoReturn:
    if isinstance(err, ItemNotFoundError):
        raise HomeAssistantError(f"Unknown expiry item ID: {err.args[0]}") from err
    raise HomeAssistantError(str(err)) from err


async def _require_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    """Require admin for user-originated global mutation services."""
    user_id = call.context.user_id
    if user_id is None:
        return
    user = await hass.auth.async_get_user(user_id)
    if user is None or not user.is_admin:
        raise Unauthorized(context=call.context)


def _admin_only(hass: HomeAssistant, handler: _ServiceHandler) -> _ServiceHandler:
    """Wrap a mutation service with the same admin boundary as the panel."""

    @wraps(handler)
    async def wrapped(call: ServiceCall) -> dict[str, Any]:
        await _require_admin(hass, call)
        return await handler(call)

    return wrapped


async def _can_view_private(call: ServiceCall) -> bool:
    if call.context.user_id is None:
        return True
    user = await call.hass.auth.async_get_user(call.context.user_id)
    return bool(user and user.is_admin)


def _query_handler(**fixed: bool) -> _ServiceHandler:
    async def query(call: ServiceCall) -> dict[str, Any]:
        return _query(call, private=await _can_view_private(call), **fixed)

    return query


def _query(call: ServiceCall, *, private: bool, **fixed: bool) -> dict[str, Any]:
    today = local_today()
    start = parse_date(call.data["start"], "start") if "start" in call.data else None
    end = parse_date(call.data["end"], "end") if "end" in call.data else None
    if end and start and end < start:
        raise HomeAssistantError("end must not be before start")
    if "days" in call.data:
        start, end = today, today + timedelta(days=call.data["days"])
    rows = get_manager(call.hass).query(
        today,
        start=start,
        end=end,
        category=call.data.get("category"),
        important_only=call.data.get("important_only", False),
        limit=call.data.get("limit", 100),
        **fixed,
    )
    return {
        "items": [decorate(item, today, private=private) for item, _ in rows],
        "count": len(rows),
    }


async def async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "create_item"):
        return

    async def create(call: ServiceCall) -> dict[str, Any]:
        try:
            return {
                "item": decorate(
                    await get_manager(hass).async_create_item(creation_payload(hass, call.data))
                )
            }
        except ItemValidationError as err:
            _error(err)

    async def update(call: ServiceCall) -> dict[str, Any]:
        try:
            changes = {key: value for key, value in call.data.items() if key in _UPDATE_KEYS}
            return {
                "item": decorate(
                    await get_manager(hass).async_update_item(
                        call.data["item_id"],
                        changes,
                        expected_revision=call.data.get("expected_revision"),
                    )
                )
            }
        except (ItemNotFoundError, ItemValidationError) as err:
            _error(err)

    async def delete(call: ServiceCall) -> dict[str, Any]:
        try:
            item = await get_manager(hass).async_delete_item(
                call.data["item_id"], expected_revision=call.data.get("expected_revision")
            )
            return {"deleted": True, "item_id": item.id}
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def renew(call: ServiceCall) -> dict[str, Any]:
        try:
            new_date = (
                parse_date(call.data["new_expiry_date"], "new_expiry_date")
                if call.data.get("new_expiry_date")
                else None
            )
            opening = (
                parse_date(call.data["new_actionable_from"], "new_actionable_from")
                if call.data.get("new_actionable_from")
                else None
            )
            manager = get_manager(hass)
            complete = (
                manager.async_complete if call.service == "complete_item" else manager.async_renew
            )
            return {
                "item": decorate(
                    await complete(
                        call.data["item_id"],
                        new_date,
                        new_actionable_from=opening,
                        expected_revision=call.data.get("expected_revision"),
                    )
                )
            }
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def close(call: ServiceCall) -> dict[str, Any]:
        try:
            return {
                "item": decorate(
                    await get_manager(hass).async_close(
                        call.data["item_id"],
                        call.data.get("reason"),
                        expected_revision=call.data.get("expected_revision"),
                    )
                )
            }
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def reopen(call: ServiceCall) -> dict[str, Any]:
        try:
            return {
                "item": decorate(
                    await get_manager(hass).async_reopen(
                        call.data["item_id"], expected_revision=call.data.get("expected_revision")
                    )
                )
            }
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def acknowledge(call: ServiceCall) -> dict[str, Any]:
        try:
            return {
                "item": decorate(
                    await get_manager(hass).async_acknowledge(
                        call.data["item_id"],
                        True,
                        expected_revision=call.data.get("expected_revision"),
                    )
                )
            }
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def reset_acknowledgement(call: ServiceCall) -> dict[str, Any]:
        try:
            return {
                "item": decorate(
                    await get_manager(hass).async_acknowledge(
                        call.data["item_id"],
                        False,
                        expected_revision=call.data.get("expected_revision"),
                    )
                )
            }
        except (ItemNotFoundError, ValueError) as err:
            _error(err)

    async def search(call: ServiceCall) -> dict[str, Any]:
        private = await _can_view_private(call)
        rows = get_manager(hass).search(
            call.data["query"],
            limit=call.data["limit"],
            include_closed=call.data["include_closed"],
            search_aliases=private,
        )
        return {"items": [decorate(item, private=private) for item in rows], "count": len(rows)}

    hass.services.async_register(
        DOMAIN,
        "create_item",
        _admin_only(hass, create),
        schema=vol.Schema(CREATE_FIELDS),
        supports_response=SupportsResponse.OPTIONAL,
    )
    identity: dict[Any, Any] = {
        vol.Required("item_id"): cv.string,
        vol.Optional("expected_revision"): vol.All(vol.Coerce(int), vol.Range(min=1)),
    }
    update_schema: dict[Any, Any] = {**identity, **UPDATE_FIELDS}
    hass.services.async_register(
        DOMAIN,
        "update_item",
        _admin_only(hass, update),
        schema=vol.Schema(update_schema),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "delete_item",
        _admin_only(hass, delete),
        schema=vol.Schema(identity),
        supports_response=SupportsResponse.OPTIONAL,
    )
    for action in ("renew_item", "complete_item"):
        hass.services.async_register(
            DOMAIN,
            action,
            _admin_only(hass, renew),
            schema=vol.Schema(
                {
                    **identity,
                    vol.Optional("new_expiry_date"): cv.string,
                    vol.Optional("new_actionable_from"): cv.string,
                }
            ),
            supports_response=SupportsResponse.OPTIONAL,
        )
    hass.services.async_register(
        DOMAIN,
        "close_item",
        _admin_only(hass, close),
        schema=vol.Schema({**identity, vol.Optional("reason"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "reopen_item",
        _admin_only(hass, reopen),
        schema=vol.Schema(identity),
        supports_response=SupportsResponse.OPTIONAL,
    )
    acknowledgement_schema = vol.Schema(identity)
    hass.services.async_register(
        DOMAIN,
        "acknowledge_item",
        _admin_only(hass, acknowledge),
        schema=acknowledgement_schema,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "reset_acknowledgement",
        _admin_only(hass, reset_acknowledgement),
        schema=acknowledgement_schema,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "search_items",
        search,
        schema=vol.Schema(
            {
                vol.Required("query"): cv.string,
                vol.Optional("limit", default=25): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=500)
                ),
                vol.Optional("include_closed", default=False): cv.boolean,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    common = {
        vol.Optional("category"): cv.string,
        vol.Optional("important_only", default=False): cv.boolean,
        vol.Optional("limit", default=100): vol.All(vol.Coerce(int), vol.Range(min=1, max=500)),
    }
    between_schema: dict[Any, Any] = {
        vol.Required("start"): cv.string,
        vol.Required("end"): cv.string,
    }
    between_schema.update(common)
    hass.services.async_register(
        DOMAIN,
        "get_upcoming",
        _query_handler(),
        schema=vol.Schema(
            {
                vol.Optional("days", default=180): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=36500)
                ),
                **common,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_actionable",
        _query_handler(actionable_only=True),
        schema=vol.Schema(common),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_urgent",
        _query_handler(urgent_only=True),
        schema=vol.Schema(common),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_expired",
        _query_handler(expired_only=True),
        schema=vol.Schema(common),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_between",
        _query_handler(),
        schema=vol.Schema(between_schema),
        supports_response=SupportsResponse.ONLY,
    )


def async_unregister_services(hass: HomeAssistant) -> None:
    for service in (*MUTATIONS, *QUERIES):
        hass.services.async_remove(DOMAIN, service)
