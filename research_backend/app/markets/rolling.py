"""Manual terminal observation only. Each pinned route has an independent, fenced cursor."""
import asyncio
from contextlib import aclosing, suppress
from functools import partial
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request

from ..worker_lifecycle import acquire_or_release, owned_thread, finish_cleanup
from . import instrument_registry as registry, kite, providers, stream_plan as plans, stream_sources, stream_store
from .contracts import check
from .. import event_transitions

router = APIRouter(prefix="/rolling", route_class=registry.RegistryRoute)


def _service(request):
    service = getattr(request.app.state, "rolling", None)
    check(service is not None, "Open the interactive terminal to manage rolling capture", 409)
    return service


@router.get("")
async def status(request: Request):
    service = _service(request)
    return await owned_thread(service.snapshot)


@router.post("")
async def change(request: Request, req: plans.Change):
    return await _service(request).change(req)


@router.get("/{stream_id}")
def replay(stream_id: registry.Key, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=1000)):
    rows = stream_store.replay(stream_id, after=after, limit=limit)
    return dict(stream_id=stream_id, after=after, order_authority=False,
                events=[{k:v for k,v in row.items() if k != "source_id"} for row in rows])


def _summary(group):
    try:
        state = stream_store.status(group["stream_id"])
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        return dict(seq=0, cursor=0, gaps=0, segments=0, generation=0, watermarks={}, active=False)
    return {k:state[k] for k in ("seq","cursor","segments","gaps","generation","watermarks","active")}


def _guard(conn, *, plan, group, interval):
    state, _, current = plans.window(conn,plan,group,providers.now())
    return state == "OPEN" and current == interval


def _gap(items, stamp, reason):
    return [dict(identity=item["identity"], observed_ms=stamp, received_ms=stamp, ordinal=0,
                 bid=None, ask=None, kind="GAP", reason=reason) for item in items]


def _checked(items, rows, interval):
    allowed = {item["identity"]:item for item in items}
    for row in rows:
        entry = allowed.get(row["identity"])
        if entry is None or row["kind"] not in ("QUOTE","GAP"):
            raise ValueError("Unregistered observation")
        if row["kind"] == "QUOTE":
            bid, ask = row["bid"],row["ask"]
            if not (row.get("source_id") and 0 < bid <= ask and
                    bid % entry["tick_size"] == ask % entry["tick_size"] == 0 and
                    interval[1] <= row["observed_ms"] < interval[2]):
                raise ValueError("Invalid observation")
    return rows


async def _next_batch(feed, remaining):
    try:
        return await asyncio.wait_for(anext(feed), timeout=min(25, remaining))
    except (TimeoutError, StopAsyncIteration):
        raise stream_sources.SourceError("SOURCE_TIMEOUT") from None


class ObservationDenied(Exception):
    """End a scoped capture without publishing the late response or retrying."""


class Observer:
    def __init__(self, *, app=None, max_rows=50000, segment_ms=28_800_000, observation_guard=None):
        self.app = app
        self.observation_guard = observation_guard
        self.bounds = dict(max_rows=max_rows, segment_ms=segment_ms)
        self.tasks = {}
        self.owners = {}
        self.states = {}
        self.lock = asyncio.Lock()
        self.closed = False

    def snapshot(self):
        plan = plans.current()
        groups = []
        for group in plan["groups"]:
            key = group["stream_id"]
            state = self.states.get(key, "STARTING") if plan["enabled"] else "STOPPED"
            summary = _summary(group)
            if state == "OBSERVING" and not summary["active"]:
                state = "LEASE_LOST"
            groups.append(dict(group, **summary, state=state))
        return dict({k:plan[k] for k in plans.EMPTY}, groups=groups, server_ms=providers.now(), order_authority=False)

    async def _replace(self, plan):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.tasks.clear()
        self.states.clear()
        if plan["enabled"] and not self.closed:
            for group in plan["groups"]:
                key = group["stream_id"]
                self.tasks[key] = asyncio.create_task(self._run(plan,group))

    async def resume(self):
        # Reopen only an explicitly confirmed plan. No plan means no providers.
        async with self.lock:
            if not self.closed:
                try:
                    plan = await owned_thread(plans.current)
                except HTTPException:
                    # Preserve local access to health and recovery on a broken plan.
                    plan = plans.EMPTY
                await self._replace(plan)

    async def change(self, req):
        # A dropped browser connection must not strand a committed stop or start.
        return await asyncio.shield(self._apply(req))

    async def _apply(self, req):
        async with self.lock:
            check(not self.closed, "Observer is shutting down", 409)
            plan = await owned_thread(plans.change, req)
            await self._replace(plan)
            return await owned_thread(self.snapshot)

    async def shutdown(self):
        self.closed = True
        await finish_cleanup(self._drain())

    async def _drain(self):
        async with self.lock:
            await self._replace(plans.EMPTY)

    async def _run(self, plan, group):
        key = group["stream_id"]
        delay = 1
        while not self.closed:
            try:
                state, items, interval = await owned_thread(plans.inspect,plan,group)
                self.states[key] = state
                if state == "STOPPED":
                    return
                if state != "OPEN":
                    await asyncio.sleep(2)
                    continue
                await self._observe(plan,group,items,interval)
                delay = 1
            except ObservationDenied:
                self.states[key] = "OBSERVATION_DENIED"
                return
            except stream_sources.SourceError as exc:
                self.states[key] = exc.code
                if not exc.retryable:
                    return
            except HTTPException:
                self.states[key] = "CHECK_OWNERSHIP"
            except Exception:
                # Provider URLs, file paths and credentials must never enter operator status.
                self.states[key] = "CHECK_STORAGE"
            # A release failure in a finally block can mask CancelledError.
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            if self.closed:
                return
            await asyncio.sleep(delay)
            delay = min(30,delay*2)

    async def _observe(self, plan, group, items, interval):
        key, owner = group["stream_id"],uuid4().hex
        window = partial(_guard,plan=plan,group=group,interval=interval)
        scope = self.observation_guard

        def authorized():
            if scope is not None:
                for item in items:
                    if scope("OBSERVE", scope.binding.pool, item["identity"], None, 0) is not None:
                        raise ObservationDenied

        def guard(conn):
            authorized()
            return window(conn)

        state = await acquire_or_release(
            asyncio.to_thread(stream_store.claim, key, owner, guard=guard, **self.bounds),
            lambda acquired: owned_thread(stream_store.release, key, owner, acquired["generation"]),
        )
        lease = key,owner,state["generation"]
        self.owners[key] = (owner, state["generation"])
        cursor = state["cursor"]

        async def write(until, rows):
            nonlocal cursor, state
            state = await owned_thread(
                stream_store.append, *lease, expected_cursor=cursor, cursor=until, rows=rows, guard=guard,
                transition=lambda conn,*args:event_transitions.observations(conn,items,*args))
            cursor = until

        def check_access(opening=False):
            authorized()
            if scope is not None and (lease[2] != scope.binding.generation or
                                      state["source_id"] not in (None, scope.binding.source)):
                raise ObservationDenied
            if group["provider"] == "KITE":
                venue = group["venue"]
                info = kite.status(SimpleNamespace(app=self.app)) if self.app else {}
                saved = getattr(self.app.state,"kite_result",None) if self.app else None
                if (not info.get("session") or
                        (opening and info["venues"].get(venue) != "available") or
                        (saved or {}).get("venues",{}).get(venue) in ("disabled","denied")):
                    raise stream_sources.SourceError("LOGIN_REQUIRED")

        async def before_read():
            check_access()
            await owned_thread(stream_store.heartbeat,*lease,guard=guard)
            authorized()

        try:
            self.states[key] = "CONNECTING"
            check_access(opening=True)
            if 0 < cursor < interval[1]:
                gap = [dict(row,start_ms=cursor,end_ms=interval[1]) for row in
                       _gap(items,providers.now(),"WINDOW_BOUNDARY")]
                await write(interval[1],gap)
            # Direct paper observers pin this generation. Replacing the owner on
            # a transient MT5 read failure would strand their protective readers.
            delay = 1
            while True:
                source = scope.binding.source if scope is not None else state["source_id"]
                feed = stream_sources.batches(items, cursor, interval[1], expected_source=source,
                                              before_read=before_read)
                async with aclosing(feed):
                    while True:
                        check_access()
                        remaining = (interval[2]-providers.now())/1000
                        if remaining <= 0:
                            return
                        try:
                            until, rows = await _next_batch(feed, remaining)
                        except stream_sources.SourceError as exc:
                            if group["provider"] != "MT5" or not exc.retryable:
                                raise
                            self.states[key] = exc.code
                            # Fence the old quote immediately. Never advance the
                            # cursor over a failed read or retry an ambiguous write.
                            await write(cursor, _gap(items, providers.now(), exc.code))
                            break
                        if not cursor < until <= min(providers.now()+1,interval[2]):
                            raise ValueError("Invalid high water mark")
                        check_access()
                        if scope is not None and any(r["kind"] == "QUOTE" and r.get("source_id") != source
                                                     for r in rows):
                            raise ObservationDenied
                        await write(until,_checked(items,rows,interval))
                        delay = 1
                        self.states[key] = "OBSERVING" if any(r["kind"] == "QUOTE" for r in rows) else "GAP"
                remaining = (interval[2] - providers.now()) / 1000
                if remaining <= 0:
                    return
                await asyncio.sleep(min(delay, remaining))
                if providers.now() >= interval[2]:
                    return
                delay = min(10, delay * 2)
                # Recheck consent and lease before reopening the same source.
                await before_read()
        except stream_sources.SourceError as exc:
            await write(cursor,_gap(items,providers.now(),exc.code))
            raise
        except ValueError:
            await write(cursor,_gap(items,providers.now(),"INVALID_TICK"))
            raise
        finally:
            if self.owners.get(key) == lease[1:]:
                self.owners.pop(key)
            with suppress(HTTPException):
                await owned_thread(stream_store.release,*lease)
