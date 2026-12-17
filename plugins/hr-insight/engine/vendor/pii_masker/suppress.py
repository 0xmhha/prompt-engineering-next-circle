from __future__ import annotations


def _needs_complement(hidden_count: int, hidden_sum: int, k: int) -> bool:
    """Return True when hidden cells can be isolated or total fewer than k people."""
    return hidden_count == 1 or (hidden_count > 0 and hidden_sum < k)


def _complete_1d_suppression(
    counts: dict[str, int],
    hidden: set[str],
    k: int,
) -> set[str]:
    hidden_sum = sum(counts[key] for key in hidden)
    while _needs_complement(len(hidden), hidden_sum, k):
        remaining = [key for key in counts if key not in hidden]
        if not remaining:
            break
        comp = min(remaining, key=lambda key: (counts[key], key))
        hidden.add(comp)
        hidden_sum += counts[comp]
    return hidden


def suppress_counts_1d(
    counts: dict[str, int],
    k: int = 5,
    has_total: bool = True,
) -> set[str]:
    """Return keys to suppress under primary (<k) and 1D complementary suppression."""
    if not counts:
        return set()
    hidden = {key for key, count in counts.items() if count < k}
    if has_total:
        return _complete_1d_suppression(counts, hidden, k)
    return hidden


def suppress_band_counts(
    total_n: int,
    band_counts: dict[str, int],
    k: int = 5,
) -> set[str]:
    """Suppress bands where c < k or total_n - c < k, plus complementary protection."""
    if not band_counts:
        return set()
    hidden = {
        band
        for band, count in band_counts.items()
        if count < k or (total_n - count) < k
    }
    return _complete_1d_suppression(band_counts, hidden, k)


def suppress_table_2d(
    matrix: dict[tuple[str, str], int],
    k: int = 5,
) -> set[tuple[str, str]]:
    """Run fixed-point primary and complementary suppression across 2D rows and columns."""
    if not matrix:
        return set()

    hidden: set[tuple[str, str]] = {
        cell for cell, count in matrix.items() if count < k
    }
    rows = sorted({r for r, _ in matrix})
    cols = sorted({c for _, c in matrix})

    row_cells = {
        r: sorted((r, c) for rr, c in matrix if rr == r)
        for r in rows
    }
    col_cells = {
        c: sorted((r, c) for r, cc in matrix if cc == c)
        for c in cols
    }

    changed = True
    while changed:
        changed = False
        for r in rows:
            cells = row_cells[r]
            hidden_in_row = [cell for cell in cells if cell in hidden]
            hidden_sum = sum(matrix[cell] for cell in hidden_in_row)
            if _needs_complement(len(hidden_in_row), hidden_sum, k):
                open_in_row = [cell for cell in cells if cell not in hidden]
                if open_in_row:
                    comp = min(open_in_row, key=lambda cell: (matrix[cell], cell))
                    hidden.add(comp)
                    changed = True

        for c in cols:
            cells = col_cells[c]
            hidden_in_col = [cell for cell in cells if cell in hidden]
            hidden_sum = sum(matrix[cell] for cell in hidden_in_col)
            if _needs_complement(len(hidden_in_col), hidden_sum, k):
                open_in_col = [cell for cell in cells if cell not in hidden]
                if open_in_col:
                    comp = min(open_in_col, key=lambda cell: (matrix[cell], cell))
                    hidden.add(comp)
                    changed = True

    return hidden


def suppress_hierarchy(
    children_by_parent: dict[str, dict[str, int]],
    k: int = 5,
    has_root_total: bool = True,
) -> tuple[set[str], set[tuple[str, str]]]:
    """Run fixed-point complementary suppression across child->parent and parent->root levels."""
    if not children_by_parent:
        return set(), set()

    parent_totals = {
        parent: sum(teams.values())
        for parent, teams in children_by_parent.items()
    }
    suppressed_parents: set[str] = {
        parent for parent, total in parent_totals.items() if total < k
    }
    suppressed_children: set[tuple[str, str]] = {
        (parent, team)
        for parent, teams in children_by_parent.items()
        for team, count in teams.items()
        if count < k
    }

    sorted_parents = sorted(children_by_parent)
    changed = True
    while changed:
        changed = False

        # 1. Parent -> root total complementary check
        hidden_parent_sum = sum(parent_totals[p] for p in suppressed_parents)
        if has_root_total and _needs_complement(
            len(suppressed_parents), hidden_parent_sum, k
        ):
            open_parents = [p for p in sorted_parents if p not in suppressed_parents]
            if open_parents:
                comp_parent = min(open_parents, key=lambda p: (parent_totals[p], p))
                suppressed_parents.add(comp_parent)
                changed = True

        # 2. Child <-> parent checks
        for parent in sorted_parents:
            teams = children_by_parent[parent]
            hidden_teams = [t for t in teams if (parent, t) in suppressed_children]
            open_teams = [t for t in teams if (parent, t) not in suppressed_children]

            if parent not in suppressed_parents:
                hidden_sum = sum(teams[t] for t in hidden_teams)
                if _needs_complement(len(hidden_teams), hidden_sum, k):
                    if open_teams:
                        comp_team = min(open_teams, key=lambda t: (teams[t], t))
                        suppressed_children.add((parent, comp_team))
                        changed = True
                    else:
                        # Single-team parent whose only child is hidden: showing parent leaks child.
                        suppressed_parents.add(parent)
                        changed = True
            elif has_root_total and teams and not hidden_teams:
                # Suppressed parent with all children shown allows summing children to recover parent.
                comp_team = min(open_teams, key=lambda t: (teams[t], t))
                suppressed_children.add((parent, comp_team))
                changed = True

        # 3. Root total <-> hidden children under suppressed parents check
        if has_root_total and suppressed_parents:
            hidden_under_suppressed = [
                (p, t)
                for p in sorted_parents
                if p in suppressed_parents
                for t in children_by_parent[p]
                if (p, t) in suppressed_children
            ]
            hidden_under_sum = sum(
                children_by_parent[p][t] for p, t in hidden_under_suppressed
            )
            if _needs_complement(len(hidden_under_suppressed), hidden_under_sum, k):
                open_under_suppressed = [
                    (p, t)
                    for p in sorted_parents
                    if p in suppressed_parents
                    for t in children_by_parent[p]
                    if (p, t) not in suppressed_children
                ]
                if open_under_suppressed:
                    comp_p, comp_t = min(
                        open_under_suppressed,
                        key=lambda pt: (children_by_parent[pt[0]][pt[1]], pt[0], pt[1]),
                    )
                    suppressed_children.add((comp_p, comp_t))
                    changed = True

    return suppressed_parents, suppressed_children
