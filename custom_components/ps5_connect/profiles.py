"""Normalize console profile IDs without losing 64-bit account values."""

import base64
import re
from secrets import randbits

from .api import EngineError
from .ava_wire import AvaTransportError, RpcError


ACCOUNT_ID = re.compile(r"0x[0-9a-fA-F]{1,16}\Z")


def account_forms(value):
    """The registry stores a little-endian uint64; pairing uses its eight bytes."""
    if not isinstance(value, str) or not ACCOUNT_ID.fullmatch(value):
        return None, None
    number = int(value, 16)
    if number == 0:
        return None, None
    raw = number.to_bytes(8, "little")
    return f"0x{number:016x}", base64.b64encode(raw).decode("ascii")


def random_account_id():
    """Produce a nonzero registry ID as a JSON string, never a rounded number."""
    number = 0
    while number == 0:
        number = randbits(64)
    return f"0x{number:016x}"


def profile_users(info):
    """Associate slots only when their name identifies one local user."""
    if not isinstance(info, dict) or info.get("ok") is not True:
        raise EngineError("Invalid profile reply")
    users, slots = info.get("users"), info.get("slots")
    if not isinstance(users, list) or not isinstance(slots, list):
        raise EngineError("Incomplete profile reply")
    names = {}
    for user in users:
        if not isinstance(user, dict) or not isinstance(user.get("uid"), int):
            raise EngineError("Invalid console user")
        name = user.get("username", "").strip()
        if name:
            names[name] = names.get(name, 0) + 1
    named = [slot for slot in slots if isinstance(slot, dict) and slot.get("name", "").strip()]
    output = []
    for user in users:
        name = user.get("username", "").strip()
        matches = [slot for slot in named if slot["name"].strip() == name] if names.get(name) == 1 else []
        if not matches and len(users) == len(named) == 1:
            matches = named
        slot = matches[0] if len(matches) == 1 else None
        account_hex, account_b64 = account_forms(slot.get("id")) if slot else (None, None)
        slot_number = slot.get("slot") if slot else None
        if not isinstance(slot_number, int) or not 1 <= slot_number <= 16:
            slot_number = None
        output.append({
            "uid": user["uid"], "uid_hex": user.get("uid_hex"),
            "name": user.get("username", ""), "slot": slot_number,
            "activated": bool(slot.get("activated")) if slot else False,
            "offline_activated": bool(slot.get("offline_activated")) if slot else False,
            "account_id_hex": account_hex, "account_id_b64": account_b64,
            "avatar": None,
        })
    return output


async def users_with_avatars(engine):
    info = await engine.profile_info()
    users = profile_users(info)
    for user in users:
        try:
            user["avatar"] = await engine.avatar(user["uid"])
        except AvaTransportError:
            raise
        except RpcError:
            # Stock avatars have no readable cached PNG on some consoles.
            pass
    return {"users": users, "foreground_uid": info.get("uid", 0)}


async def activate_user(engine, uid):
    if not isinstance(uid, int) or uid <= 0:
        raise EngineError("Invalid console user ID")
    before_info = await engine.profile_info()
    before = profile_users(before_info)
    matches = [user for user in before if user["uid"] == uid]
    if len(matches) != 1 or not isinstance(matches[0]["slot"], int):
        raise EngineError("Cannot identify this user's account slot")
    user = matches[0]
    if user["activated"] or user["account_id_hex"]:
        raise EngineError("This account already has an ID; activation refused")
    raw_slot = next((item for item in before_info["slots"]
                     if isinstance(item, dict) and item.get("slot") == user["slot"]), None)
    raw_id = raw_slot.get("id") if raw_slot else None
    if not isinstance(raw_id, str) or not ACCOUNT_ID.fullmatch(raw_id) or int(raw_id, 16):
        raise EngineError("This account's previous ID could not be verified as empty")
    known = {account_forms(item.get("id"))[0] for item in before_info["slots"]
             if isinstance(item, dict)}
    account_id = random_account_id()
    while account_id in known:
        account_id = random_account_id()
    result = await engine.activate_account(user["slot"], account_id)
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise EngineError("The console refused account activation")
    after = profile_users(await engine.profile_info())
    updated = next((item for item in after if item["uid"] == uid), None)
    if (not updated or updated["slot"] != user["slot"]
            or not updated["activated"] or updated["account_id_hex"] != account_id):
        raise EngineError("Activation was sent, but the account could not be verified")
    return {"user": updated}


async def prepare_user(engine, uid):
    """Resolve one selected profile, activating only a verified empty slot."""
    if type(uid) is not int or not 0 < uid <= 2**32 - 1:
        raise EngineError("Invalid console user ID")
    users = profile_users(await engine.profile_info())
    matches = [user for user in users if user["uid"] == uid]
    if len(matches) != 1 or type(matches[0]["slot"]) is not int:
        raise EngineError("Cannot identify this user's account slot")
    user = matches[0]
    if not user["activated"]:
        if user["account_id_hex"]:
            raise EngineError("This account has an ID but is not active; resolve it on the console")
        user = (await activate_user(engine, uid))["user"]
    if not user["activated"] or not user["account_id_b64"]:
        raise EngineError("The selected profile is not ready for Remote Play")
    return {"user": user}


def validate_pin_status(value):
    if not isinstance(value, dict) or not isinstance(value.get("state"), str):
        raise EngineError("Invalid Remote Play status")
    seconds = value.get("seconds_left", 0)
    if not isinstance(seconds, int):
        raise EngineError("Invalid PIN lifetime")
    return {"state": value["state"], "pin": value.get("pin", ""),
            "seconds_left": max(0, seconds), "err": value.get("err", "")}


async def read_pin_status(engine, *, uid=None):
    """Compare PS5Upload's PIN account with the selected profile without exposing either ID."""
    raw = await engine.pin_status()
    result = validate_pin_status(raw)
    if uid is not None:
        result["account_matches"] = None
        reported = raw.get("account_id")
        if isinstance(reported, str) and reported:
            users = profile_users(await engine.profile_info())
            matches = [user for user in users if user["uid"] == uid]
            if len(matches) == 1 and matches[0]["account_id_b64"]:
                result["account_matches"] = reported == matches[0]["account_id_b64"]
    return result


async def generate_pin(engine, *, uid=None):
    result = await engine.request_pin()
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise EngineError("The console refused the Remote Play PIN request")
    return await read_pin_status(engine, uid=uid)
