"""Manual API workers and ordered cleanup under the existing profile owner."""

import asyncio
import logging

log = logging.getLogger(__name__)


async def finish_cleanup(coro):
    """Delay caller cancellation without cancelling or repeating the teardown."""
    # wait() neither cancels the child nor propagates its exception. Read
    # the result exactly once below, preserving a prior caller cancellation.
    cleanup = asyncio.ensure_future(coro)
    cancelled = None
    while not cleanup.done():
        try:
            await asyncio.wait({cleanup})
        except asyncio.CancelledError as exc:
            cancelled = exc
    try:
        result = cleanup.result()
    except Exception as exc:
        if cancelled is not None:
            raise cancelled from exc
        raise
    if cancelled is not None:
        raise cancelled
    return result


async def owned_thread(fn, /, *args, **kwargs):
    """A cancelled asyncio wrapper cannot stop a running writer thread."""
    return await finish_cleanup(asyncio.to_thread(fn, *args, **kwargs))


async def acquire_or_release(acquire, release):
    """If cancelled while a lease is committing, undo only the successful claim."""
    claim = asyncio.ensure_future(acquire)
    try:
        return await finish_cleanup(claim)
    except asyncio.CancelledError as cancelled:
        if not claim.cancelled() and claim.exception() is None and claim.result() is not None:
            try:
                await finish_cleanup(release(claim.result()))
            except Exception as exc:
                raise cancelled from exc
        raise


async def finish_recordings(keys, finalize):
    """Attempt each recording, even if storage failed for an earlier job."""
    errors = []
    for key in keys:
        try:
            await finalize(key)
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise ExceptionGroup("Recording shutdown failed", errors)


class ManualWorkers:
    def __init__(self, timeout: float, cancel_timeout: float):
        self.timeout = timeout
        self.cancel_timeout = cancel_timeout
        self.started = []
        self.remaining = set()

    def start(self, coro):
        try:
            task = asyncio.create_task(coro)
        except BaseException:
            coro.close()
            raise
        self.started.append(task)
        return task

    def abort_startup(self):
        # Cancel synchronously before scheduling the cleanup task. A partially
        # constructed API must never give these workers a first event-loop turn.
        for task in self.started:
            if not task.done() and not task.cancelling():
                task.cancel()
        return self._abort()

    async def _abort(self):
        await self.tasks("startup", self.started)
        await self.join()

    async def step(self, name, coro, *, timeout=None):
        limit = self.timeout if timeout is None else timeout
        try:
            task = asyncio.ensure_future(coro)
            _, pending = await asyncio.wait([task], timeout=limit)
            if pending:
                log.warning("Shutdown step %s timed out after %.1fs", name, limit)
                task.cancel()
                await self._wait_cancelled(name, pending)
            if task.done():
                task.result()
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
            log.warning("Shutdown step %s was cancelled", name)
        except Exception:
            log.exception("Shutdown step %s failed", name)

    async def tasks(self, name, tasks, *, cancel_first=False):
        """Offer cooperative shutdown, issuing at most one cancellation per worker."""
        immediate = tasks if cancel_first is True else (cancel_first or ())
        for task in immediate:
            if not task.done() and not task.cancelling():
                task.cancel()
        cancelling = {t for t in tasks if not t.done() and t.cancelling()}
        if cancelling:
            await self._wait_cancelled(name, cancelling)
        cooperative = {t for t in tasks if not t.done() and t not in cancelling}
        if cooperative:
            _, pending = await asyncio.wait(cooperative, timeout=self.timeout)
            if pending:
                log.warning("Shutdown tasks %s timed out after %.1fs", name, self.timeout)
                for task in pending:
                    if not task.done() and not task.cancelling():
                        task.cancel()
                await self._wait_cancelled(name, pending)
        for task in tasks:
            if task.done() and not task.cancelled():
                error = task.exception()
                if error is not None:
                    log.error("Shutdown task %s failed: %s", name, type(error).__name__)

    async def _wait_cancelled(self, name, pending):
        _, remaining = await asyncio.wait(pending, timeout=self.cancel_timeout)
        if remaining:
            self.remaining.update(remaining)
            log.warning("Shutdown tasks %s did not finish %.1fs after cancel", name, self.cancel_timeout)

    async def join(self):
        """Deadlines allow other cleanup to proceed but never transfer ownership."""
        if self.remaining:
            await asyncio.gather(*self.remaining, return_exceptions=True)
            self.remaining.clear()
