"""Deterministic single-worker study. Only supplied stub outcomes are scheduled."""

from dataclasses import dataclass, replace

from ..clock import Delivery, Request, Tick
from . import Review


@dataclass(frozen=True, slots=True)
class Job:
    request: Request
    service_ms: int
    publication_ms: int = 0
    polling_ms: int = 0
    verdict: str = "PASS"
    timeout_ms: int = 60_000
    priority: int = 0


@dataclass(frozen=True, slots=True)
class Timing:
    job: Job
    worker: str
    hardware: str
    competing_load: str
    depth: int
    review: Review
    discard: str | None

    @property
    def delays(self) -> dict[str, int]:
        r, d = self.review.request, self.review.delivery
        if d is None:
            raise ValueError("delivery unavailable")
        return dict(
            inputs=r.requested_ms - r.close_ms,
            enqueue=r.enqueued_ms - r.requested_ms,
            queue=r.start_ms - r.enqueued_ms,
            service=d.finished_ms - r.start_ms,
            publication=d.publication.ms - d.finished_ms,
            polling=d.first_visible.ms - d.publication.ms,
        )

    def missed_stage(self, at: Tick) -> str | None:
        """Classify one independently eligible retest before a successful delivery."""
        delivery = self.review.delivery
        if self.discard or not delivery:
            return self.discard or "unknown"
        if delivery.first_visible.visible(at) is None:
            return "unknown"
        if delivery.first_visible.visible(at):
            return None
        boundary = self.review.request.close_ms
        for stage, delay in self.delays.items():
            boundary += delay
            if at.ms < boundary:
                return stage
        return "polling"


def schedule(
    jobs: tuple[Job, ...],
    *,
    capacity: int,
    worker: str = "stub",
    hardware: str = "synthetic",
    competing_load: str = "none",
) -> tuple[Timing, ...]:
    """FIFO by recorded enqueue/order. Capacity includes the running job. One fixed priority."""
    if (
        type(capacity) is not int
        or capacity < 1
        or len({j.priority for j in jobs}) > 1
        or len({j.request.request_id for j in jobs}) != len(jobs)
        or len({(j.request.enqueued_ms, j.request.queue_order) for j in jobs}) != len(jobs)
    ):
        raise ValueError("ambiguous queue")
    results = []
    busy: list[int] = []
    for job in sorted(jobs, key=lambda j: (j.request.enqueued_ms, j.request.queue_order)):
        if any(
            type(x) is not int or x < 0 for x in (job.service_ms, job.publication_ms, job.polling_ms, job.timeout_ms)
        ):
            raise ValueError("invalid duration")
        r = job.request
        busy = [end for end in busy if end > r.enqueued_ms]
        depth = len(busy)
        start = max(busy, default=r.enqueued_ms)
        discard = None
        if r.enqueued_ms >= r.expiry_ms:
            discard = "EXPIRED"
        elif depth >= capacity:
            discard = "QUEUE_FULL"
        if discard:
            start = finish = published = visible = r.enqueued_ms
        elif start >= r.expiry_ms:
            start = finish = published = visible = r.expiry_ms
            discard = "EXPIRED"
            busy.append(finish)
        else:
            finish = start + min(job.service_ms, job.timeout_ms)
            busy.append(finish)
            published = finish + job.publication_ms
            visible = published + job.polling_ms
            if job.service_ms > job.timeout_ms:
                discard = "TIMEOUT"
            elif visible >= r.expiry_ms:
                discard = "EXPIRED"
        r = replace(r, start_ms=start)
        # Explicit discard receipts carry no approval, even for an otherwise positive stub.
        receipt = Delivery(
            r.request_id,
            r.consumer,
            r.permission,
            finish,
            Tick(published, r.queue_order),
            Tick(visible, r.queue_order),
            "INVALID" if discard else job.verdict,
            discard,
        )
        results.append(Timing(job, worker, hardware, competing_load, depth, Review(r, receipt), discard))
    return tuple(results)


def service_ranking(runs: tuple[tuple[Timing, ...], ...]) -> tuple[str, ...] | None:
    """Only rank a clean reversed pair with identical task and resources. Equal service is a tie."""
    if len(runs) != 2 or any(len(run) != 2 for run in runs):
        return None
    rows = [row for run in runs for row in run]
    if any(row.discard or row.job.verdict == "INVALID" for row in rows):
        return None
    tasks = {
        (
            row.hardware,
            row.worker,
            row.competing_load,
            row.job.timeout_ms,
            row.job.priority,
            r.inputs,
            r.prompt,
            r.schema,
            r.permission,
            r.snapshot_digest,
        )
        for row in rows
        for r in (row.job.request,)
    }
    names = [row.job.request.model for row in rows]
    if len(tasks) != 1 or names[:2] != names[2:][::-1] or names[0] == names[1]:
        return None
    times = {name: sum(row.delays["service"] for row in rows if row.job.request.model == name) for name in names}
    return tuple(sorted(times, key=times.__getitem__)) if len(set(times.values())) == 2 else None
