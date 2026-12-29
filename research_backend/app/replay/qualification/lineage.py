"""Local, append-only lineage and exact-payload permissions for disposable research."""

from dataclasses import dataclass
from hashlib import sha256
from threading import RLock

PURPOSES = ("fit", "proposal", "evaluation", "release", "prompt")


def _ids(values: tuple[str, ...]) -> bool:
    return (type(values) is tuple and all(type(v) is str and v.strip() for v in values)
            and len(set(values)) == len(values))


@dataclass(frozen=True)
class Artifact:
    key: str
    kind: str
    parents: tuple[str, ...] = ()
    sealed: bool = False
    disclose: bool = False
    purposes: tuple[str, ...] = PURPOSES


class Lineage:
    """Trusted registrar owns writes. Give the meter only the bound authorize_prompt callback."""

    def __init__(self) -> None:
        self._nodes: dict[str, Artifact] = {}
        self._revoked: set[str] = set()
        self._reserved_roots: set[str] = set()
        self._prompts: set[tuple[tuple[str, ...], bytes]] = set()
        self._lock = RLock()

    def add(self, item: Artifact) -> None:
        with self._lock:
            if isinstance(item.kind, str) and item.kind.strip().casefold() == "holdout" and item.sealed is not True:
                raise ValueError("holdout must be sealed")
            if (not _ids((item.key,)) or not _ids((item.kind,)) or item.key in self._nodes
                    or not _ids(item.parents) or not all(k in self._nodes for k in item.parents)
                    or (not item.parents and item.kind not in ("snapshot", "label", "holdout"))
                    or type(item.sealed) is not bool or type(item.disclose) is not bool
                    or not _ids(item.purposes) or not set(item.purposes) <= set(PURPOSES)):
                raise ValueError("invalid lineage or unknown ancestry")
            self._nodes[item.key] = item

    def reserve_holdout(self, manifest: str, sources: tuple[str, ...]) -> None:
        """Claim sealed roots once, including against siblings and future derivatives."""
        with self._lock:
            if not _ids(sources) or (sources and not self.allowed(sources, "evaluation")):
                raise ValueError("evaluation source denied")
            todo = list(sources)
            visited: set[str] = set()
            roots = set() if sources else {manifest}
            while todo:
                key = todo.pop()
                if key in visited:
                    continue
                visited.add(key)
                item = self._nodes[key]
                if item.parents:
                    todo.extend(item.parents)
                elif not item.sealed:
                    raise ValueError("holdout ancestry must be sealed")
                else:
                    roots.add(key)
            if roots & self._reserved_roots:
                raise ValueError("holdout ancestry already reserved")
            self.add(Artifact(manifest, "holdout", sources, sealed=True))
            self._reserved_roots.update(roots)

    def correct(self, key: str) -> None:
        """Invalidate the old revision, including every descendant. Corrected evidence needs a new ID."""
        with self._lock:
            if key not in self._nodes:
                raise ValueError("unknown lineage")
            self._revoked.add(key)

    def allowed(self, source_ids: tuple[str, ...], purpose: str) -> bool:
        with self._lock:
            if not source_ids or not _ids(source_ids) or purpose not in PURPOSES:
                return False
            todo = list(source_ids)
            checked: set[str] = set()
            while todo:
                key = todo.pop()
                if key in checked:
                    continue
                item = self._nodes.get(key)
                if (not item or key in self._revoked or purpose not in item.purposes
                        or (item.sealed and purpose != "evaluation")
                        or (purpose == "prompt" and not item.disclose)):
                    return False
                checked.add(key)
                todo.extend(item.parents)
            return True

    def register_prompt(self, source_ids: tuple[str, ...], payload: bytes) -> None:
        with self._lock:
            if type(payload) is not bytes or not payload or not self.allowed(source_ids, "prompt"):
                raise ValueError("disclosure denied")
            self._prompts.add((source_ids, sha256(payload).digest()))

    def authorize_prompt(self, source_ids: tuple[str, ...], payload: bytes) -> bool:
        with self._lock:
            return (type(payload) is bytes and self.allowed(source_ids, "prompt")
                    and (source_ids, sha256(payload).digest()) in self._prompts)
