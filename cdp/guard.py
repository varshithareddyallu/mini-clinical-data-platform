"""Decides whether a count may be shown.

Rule 1: refuse any count below 10. Zero gets the same message as nine, because
        "nobody" is also a fact about people.
Rule 2: give at most 100 distinct answers per dataset. Repeats are always fine.
Rule 3: refuse a count that could be combined with ANY earlier answers, by adding
        and subtracting, to work out the size of a group of 1 to 9 patients.

How rule 3 works. Every answer is an equation: "these patients add up to 412".
Someone who collects answers holds a system of equations. We hold the same system
and, before giving a new answer, check what it would let them solve for.

    A = 205   A and B = 120   A and C = 100   A and B and C = 20
    A - AB - AC + ABC = 5     <- four harmless counts, one exposed group

The system is kept in reduced row echelon form (the end state of Gaussian
elimination). In that form each row has a pivot: a column that is 1 in that row
and 0 in every other. So if some group of patients can be solved for, it must be
a plain sum of rows, and we only need to look for sums that are small groups.
"""
from dataclasses import dataclass

import numpy as np

from .config import MAX_ANSWERS, MIN_CELL

SEARCH_LIMIT = 300_000
P = 2**31 - 1          # arithmetic is done modulo a prime, so it is exact: no rounding


@dataclass
class Decision:
    allowed: bool
    count: int | None = None
    reason: str | None = None


class Guard:
    """A group is a True/False array with one entry per patient."""

    def __init__(self, patients: int, min_cell: int = MIN_CELL):
        self.min_cell = min_cell
        self.rng = np.random.default_rng()
        self.rows = np.zeros((0, patients), dtype=np.int64)     # the equations, reduced
        self.pivots = np.zeros(0, dtype=np.int64)
        if patients:                                            # the total is public, so it counts as answered
            self.rows, self.pivots = self._with(np.ones(patients, dtype=bool))

    def decide(self, group: np.ndarray) -> Decision:
        size = int(group.sum())
        if size < self.min_cell:
            return Decision(False, reason=f"Fewer than {self.min_cell} patients match, so no count is shown.")
        rows, pivots = self._with(group)
        if len(rows) > MAX_ANSWERS:
            return Decision(False, reason="The limit of distinct answers for this dataset has been reached.")
        if len(rows) > len(self.rows) and self._exposes_small_group(rows, pivots):
            return Decision(False, reason=(f"Combined with counts already given out, this one would "
                                           f"reveal a group of fewer than {self.min_cell} patients."))
        self.rows, self.pivots = rows, pivots
        return Decision(True, count=size)

    def _with(self, group):
        """The system after adding one equation. Unchanged if earlier answers already imply it."""
        new = group.astype(np.int64)
        for row, pivot in zip(self.rows, self.pivots):
            if new[pivot]:
                new = (new - new[pivot] * row) % P
        if not new.any():
            return self.rows, self.pivots
        pivot = int(np.flatnonzero(new)[0])
        new = new * pow(int(new[pivot]), -1, P) % P
        cleared = (self.rows - self.rows[:, [pivot]] * new) % P
        return np.vstack([cleared, new]), np.append(self.pivots, pivot)

    def _exposes_small_group(self, rows, pivots) -> bool:
        """Is any sum of up to four rows a group of 1 to 9 patients?"""
        # Patients the answers never tell apart form one cell: their columns are identical, so keep one of each.
        mix = self.rng.integers(1, P, len(rows))
        _, column, cell, sizes = np.unique((mix[:, None] * rows % P).sum(axis=0) % P,
                                           return_index=True, return_inverse=True, return_counts=True)
        small = sizes < self.min_cell
        use = np.flatnonzero(small[cell[pivots]])               # a small group only contains small cells
        at_least = sizes[cell[pivots[use]]]                     # a group contains the whole cell of each pivot
        rows = rows[np.ix_(use, column)]

        # Give every patient a secret number: a random one in large cells, the same number r in small cells.
        # A row's key is the total of its patients' numbers, and keys add up exactly as rows do.
        # So a group of t patients from small cells always has the key t * r, and we can look it up.
        r = int(self.rng.integers(1, P))
        numbers = np.where(small, r, self.rng.integers(1, P, len(sizes))) * sizes % P
        key = (rows * numbers % P).sum(axis=1) % P

        # Join sums of up to two rows with other sums of up to two rows: up to four in total.
        # A row of zeros at the end stands for "no row".
        none = len(use)
        rows, key, at_least = np.vstack([rows, 0 * sizes]), np.append(key, 0), np.append(at_least, 0)
        i, j = np.triu_indices(none + 1, k=1)
        i, j = np.append(i, none), np.append(j, none)
        fits = at_least[i] + at_least[j] < self.min_cell
        i, j = i[fits], j[fits]
        key, at_least = (key[i] + key[j]) % P, at_least[i] + at_least[j]
        order = np.argsort(key)
        for t in range(1, self.min_cell):
            wanted = (t * r - key) % P
            first = np.searchsorted(key[order], wanted, side="left")
            matches = np.searchsorted(key[order], wanted, side="right") - first
            if matches.sum() > SEARCH_LIMIT:
                return True                                     # too many to check, so refuse to be safe
            a = np.repeat(np.arange(len(key)), matches)
            b = order[np.arange(len(a)) - np.repeat(np.cumsum(matches) - matches, matches) + np.repeat(first, matches)]
            keep = (a <= b) & (at_least[a] + at_least[b] <= t)
            a, b = a[keep], b[keep]
            for some in (slice(None, None, len(sizes) // 40 + 1), slice(None)):    # a few cells first, then all
                total = (rows[i[a], some] + rows[j[a], some] + rows[i[b], some] + rows[j[b], some]) % P
                real = total.max(axis=1, initial=0) <= 1        # every patient is either in or out
                a, b = a[real], b[real]
            if (total[real] @ sizes == t).any():
                return True
        return False
