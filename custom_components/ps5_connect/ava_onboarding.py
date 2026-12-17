"""Short-lived console service pairing sessions for the setup assistant."""

import asyncio
from secrets import token_bytes

from .ava_wire import PairingError, Session


class PairingManager:
    def __init__(self, session_factory=Session):
        self.session_factory = session_factory
        self.pending = {}
        self.lock = asyncio.Lock()

    async def cancel(self, entry_id: str) -> None:
        async with self.lock:
            session = self.pending.pop(entry_id, None)
            if session:
                session.close()

    async def begin(self, entry_id: str, console: str) -> dict:
        """Start a session; keep only one unpaired session per entry."""
        async with self.lock:
            previous = self.pending.pop(entry_id, None)
            if previous:
                previous.close()
            session = self.session_factory(console, token_bytes(32))
            try:
                await session.start()
                if session.paired:
                    await session.rpc(1)
                    return self._verified(session)
                self.pending[entry_id] = session
                return {"paired": False, "code_required": True, "expires_in": 60}
            except BaseException:
                session.close()
                raise
            finally:
                if session.paired:
                    session.close()

    async def finish(self, entry_id: str, code: str) -> dict:
        """Verify a code and discard the session on either result."""
        async with self.lock:
            session = self.pending.pop(entry_id, None)
            if session is None:
                raise PairingError("Restart the console pairing session")
            try:
                await session.pair(code)
                await session.rpc(1)
                return self._verified(session)
            finally:
                session.close()

    @staticmethod
    def _verified(session) -> dict:
        if not session.paired or not session.peer:
            raise PairingError("The console pairing could not be verified")
        return {"paired": True, "identity": session.identity.hex(),
                "peer": session.peer.hex()}
