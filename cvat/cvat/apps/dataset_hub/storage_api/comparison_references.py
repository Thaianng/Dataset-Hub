"""Reference lookup for pinned label scopes; retain duplicate names and aliases."""

from collections.abc import Iterable

ReferenceRow = tuple[str | None, str, str]


class ScopedReferences:
    def __init__(self) -> None:
        self._rows: dict[str, list[tuple[int, ReferenceRow]]] = {}
        self._size = 0

    def add(self, row: ReferenceRow) -> None:
        self._rows.setdefault(row[2], []).append((self._size, row))
        self._size += 1

    def select(self, hashes: Iterable[str]) -> list[ReferenceRow]:
        # Preserve order for exact equivalence with the original list filter.
        matches = [item for digest in hashes for item in self._rows.get(digest, ())]
        matches.sort(key=lambda pair: pair[0])
        return [row for _, row in matches]
