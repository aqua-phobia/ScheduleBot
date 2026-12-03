import asyncio
import os
import time

import aiohttp

from app.config import BASE, LOGIN_FIELD, LOGIN_URL, PASSWORD_FIELD
from app.logs import log

TRACE = os.getenv("JOURNAL_TRACE") == "1"


def _trace_configs() -> list:
    if not TRACE:
        return []
    tc = aiohttp.TraceConfig()

    async def on_start(session, ctx, params):
        ctx.t0 = time.monotonic()

    async def on_end(session, ctx, params):
        ms = (time.monotonic() - ctx.t0) * 1000
        log.info("journal %s %s -> %s (%.0f мс)", params.method, params.url.path,
                 params.response.status, ms)

    async def on_exc(session, ctx, params):
        ms = (time.monotonic() - ctx.t0) * 1000
        log.warning("journal %s %s ОШИБКА %s (%.0f мс)", params.method, params.url.path,
                    type(params.exception).__name__, ms)

    tc.on_request_start.append(on_start)
    tc.on_request_end.append(on_end)
    tc.on_request_exception.append(on_exc)
    return [tc]


class AuthError(Exception):
    pass


class NoSource(Exception):
    pass


class JournalClient:
    def __init__(self, login: str, password: str):
        self.login, self.password = login, password
        self.session: aiohttp.ClientSession | None = None
        self.lock = asyncio.Lock()

    async def _login(self):
        if self.session:
            await self.session.close()
        self.session = aiohttp.ClientSession(
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=aiohttp.ClientTimeout(total=30),
            trace_configs=_trace_configs(),
        )
        payload = {LOGIN_FIELD: self.login, PASSWORD_FIELD: self.password}
        async with self.session.post(LOGIN_URL, json=payload) as r:
            if r.status in (400, 401, 403, 422):
                raise AuthError
            r.raise_for_status()

    async def request(self, method: str, path: str, json=None, headers: dict | None = None) -> dict:
        async with self.lock:
            for attempt in range(2):
                if self.session is None or attempt == 1:
                    await self._login()
                async with self.session.request(method, BASE + path, json=json, headers=headers) as r:
                    if r.status in (401, 403):
                        continue
                    r.raise_for_status()
                    return await r.json(content_type=None)
            raise AuthError

    async def get(self, path: str, headers: dict | None = None) -> dict:
        return await self.request("GET", path, headers=headers)

    async def post(self, path: str, json=None, headers: dict | None = None) -> dict:
        return await self.request("POST", path, json, headers)

    async def close(self):
        if self.session:
            await self.session.close()
            self.session = None

clients: dict[str, JournalClient] = {}


def get_client(login: str, password: str) -> JournalClient:
    cl = clients.get(login)
    if cl is None or cl.password != password:
        cl = clients[login] = JournalClient(login, password)
    return cl
