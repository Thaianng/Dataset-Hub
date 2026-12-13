"""Equivalence to the former scan, including duplicate/ambiguous image names."""

from random import Random

from storage_api.comparison_references import ScopedReferences
from storage_api.db.assets import resolve_reference_rows


def test_scoped_references_preserve_order_duplicates_and_history():
    rows = [(f"p{i}/same.png", "same.png", f"{i:064x}") for i in range(100)]
    rows += [rows[0], rows[1]]
    saved = [("prev/old.png", "old.png", rows[0][2])]
    lookup = ScopedReferences()
    for row in rows:
        lookup.add(row)
    random = Random(95)
    references = {"same.png", "same", "p5/same.png", "prev/old.png", "absent", rows[1][2]}
    for count in (0, 1, 2, 10, 100):
        for _ in range(10):
            scoped = {row[2] for row in random.sample(rows, count)}
            expected = [row for row in rows if row[2] in scoped]
            current = lookup.select(scoped)
            assert current == expected
            assert resolve_reference_rows(references, saved+current) == resolve_reference_rows(references, saved+expected)
    assert "same.png" in resolve_reference_rows(references, lookup.select({rows[0][2],rows[1][2]}))[1]
