"""Paired console client for game, profile and Remote Play operations."""

import asyncio
import base64
from contextlib import asynccontextmanager
import re

from .api import EngineError
from .ava_wire import APP_ROOTS, RpcError, Session, translate_errors

TITLE = re.compile("[A-Z]{4}[0-9]{5}")
ACTIONS = ["list_games", "running_games", "launch", "stop", "suspend", "resume",
           "check_direct", "power", "users", "activate_account", "generate_pin", "pin_status"]


async def directories(session, root):
    names = []
    for _ in range(64):
        page, more = await session.rpc(33, (root, len(names)))
        names.extend(page)
        if not more or not page:
            return set(names), more
    return set(names), True


async def library(session):
    """Use appmeta, installed directories, registrations and app.db together."""
    installed, partial = await directories(session, APP_ROOTS[0])
    folders = set()
    for root in APP_ROOTS[1:]:
        try:
            items, more = await directories(session, root)
        except RpcError:
            # Optional external drives may be absent.
            partial |= root == "/user/app"
            continue
        folders.update(items)
        partial |= more

    registered = {}
    unavailable = False
    try:
        page = await session.rpc(51)
        registered = {row["title_id"]: row for row in page.get("apps", []) if row.get("title_id")}
        unavailable = bool(page.get("truncated") or page.get("more"))
    except RpcError:
        unavailable = True

    db = {}
    offset = 0
    total = None
    for _ in range(32):
        page = await session.rpc(56, {"offset": offset})
        if not isinstance(page.get("apps"), list):
            raise EngineError("Invalid app.db reply")
        partial |= bool(page.get("truncated") or (total is not None and total != page.get("total")))
        total = page.get("total")
        for item in page["apps"]:
            if item.get("title_id"):
                db[item["title_id"]] = item.get("name")
        if not page.get("more"):
            partial |= "more" not in page and len(page["apps"]) >= 256
            break
        next_offset = page.get("next", offset + len(page["apps"]))
        if not isinstance(next_offset, int) or next_offset <= offset:
            partial = True
            break
        offset = next_offset
    else:
        partial = True

    installed.update(t for t in folders if t in db and not t.startswith("NPXS"))
    if partial:
        installed.update(folders.intersection(registered))
    titles = []
    for tid in sorted(installed):
        if not TITLE.fullmatch(tid) or tid == "PSUP00001":
            continue
        reg = registered.get(tid, {})
        name = reg.get("title_name")
        if not name or name == tid:
            name = db.get(tid) or tid
        titles.append({"title_id": tid, "title_name": name, "system": tid.startswith("NPXS"),
                       "origin": "registered" if reg else "installed",
                       "image_backed": bool(reg.get("image_backed"))})
    return {"titles": titles, "source": "ava1", "incomplete": partial,
            "registered_unavailable": unavailable}


async def applications(session):
    result = await session.rpc(59)
    if not isinstance(result.get("procs"), list) or result.get("truncated"):
        raise EngineError("Missing or incomplete process list")
    if any(p.get("truncated") for p in result["procs"]):
        raise EngineError("Truncated process list")
    return [p for p in result["procs"] if p.get("kind") == "app"
            and not p.get("is_self") and p.get("title_id") and p.get("pid", 0) > 0]


def execution_states(apps, before, after):
    """Require matching process identities. Background and idle are ambiguous."""
    def samples(snapshot):
        return {(p.get("app_id"), p.get("pid")): p for p in snapshot.get("apps", [])
                if p.get("app_id") and p.get("pid")}

    previous, current = samples(before), samples(after)
    states = {}
    for app in apps:
        key = (app.get("app_id"), app.get("pid"))
        sample = current.get(key, {})
        old = previous.get(key, {})
        tid = app["title_id"]
        state = "unknown"
        if sample.get("title_id") == tid:
            if sample.get("stat") == 4:
                state = "stopped"
            elif (sample.get("stat") == 2
                  or (after.get("focus_available") and after.get("focus_app_id") == key[0])
                  or (old.get("title_id") == tid and old.get("runtime_us") is not None
                      and sample.get("runtime_us", 0) > old["runtime_us"])):
                state = "active"
        states.setdefault(tid, set()).add(state)
    return {tid: next(iter(values)) if len(values) == 1 else "unknown"
            for tid, values in states.items()}


class AvaClient:
    def __init__(self, console, identity, peer):
        self.console = console
        self.identity = bytes.fromhex(identity)
        self.peer = bytes.fromhex(peer)
        self.lock = asyncio.Lock()
        self.version = "unknown"

    @asynccontextmanager
    async def connection(self):
        async with self.lock:
            session = Session(self.console, self.identity, self.peer)
            try:
                await session.start()
                yield session
            finally:
                session.close()

    async def connect(self):
        async with self.connection() as session:
            self.version = (await session.rpc(1))["version"]

    async def games(self):
        async with self.connection() as session:
            with translate_errors():
                async with asyncio.timeout(90):
                    return await library(session)

    async def running(self):
        async with self.connection() as session:
            self.version = (await session.rpc(1))["version"]
            apps = await applications(session)
            if not apps:
                return apps
            try:
                before = await session.rpc(57)
                states = execution_states(apps, {}, before)
                if "unknown" in states.values():
                    await asyncio.sleep(0.25)
                    states = execution_states(apps, before, await session.rpc(57))
            except EngineError:
                states = {}
            for app in apps:
                app["execution_state"] = states.get(app["title_id"], "unknown")
            return apps

    async def control(self, action, title_id):
        tid = title_id.upper()
        if not TITLE.fullmatch(tid) or tid.startswith("NPXS") or tid == "PSUP00001":
            raise EngineError("Expected a non-system title ID")
        async with self.connection() as session:
            if action == "launch":
                return await session.rpc(50, {"title_id": tid})
            if action not in ("kill", "suspend", "resume"):
                raise EngineError("Invalid lifecycle action")
            ids = {p["app_id"] for p in await applications(session)
                   if p["title_id"].upper() == tid and p.get("app_id")}
            if len(ids) != 1:
                raise EngineError("Expected a single running application ID")
            return await session.rpc(53, {"action": action, "app_id": ids.pop()})

    async def power(self, action):
        async with self.connection() as session:
            return await session.rpc(80, {"action": action})

    async def profile_info(self):
        async with self.connection() as session:
            return await session.rpc(88)

    async def avatar(self, uid):
        if not isinstance(uid, int) or not 0 < uid < 2**32:
            raise EngineError("Invalid console user ID")
        async with self.connection() as session:
            for name in ("avatar", "picture"):
                path = f"/system_data/priv/cache/profile/0x{uid:08X}/{name}.png"
                data = bytearray()
                try:
                    for _ in range(10):
                        chunk, eof = await session.rpc(38, (path, len(data)))
                        data.extend(chunk)
                        if len(data) > 524288:
                            raise EngineError("Avatar exceeds 512 KiB")
                        if eof:
                            if data[:8] != b"\x89PNG\r\n\x1a\n":
                                raise EngineError("Invalid avatar image")
                            return "data:image/png;base64," + base64.b64encode(data).decode("ascii")
                        if not chunk:
                            raise EngineError("Avatar read stalled")
                except RpcError:
                    continue
        return None

    async def activate_account(self, slot, account_id):
        async with self.connection() as session:
            return await session.rpc(90, {"slot": slot, "id": account_id})

    async def request_pin(self):
        async with self.connection() as session:
            return await session.rpc(136, {"manual_account_id": ""})

    async def pin_status(self):
        async with self.connection() as session:
            return await session.rpc(137)

    async def call(self, *args, **kwargs):
        raise EngineError("This action requires the HTTP engine")
