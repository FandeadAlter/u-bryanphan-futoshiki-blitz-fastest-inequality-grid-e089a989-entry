"""Futoshiki Blitz solver.

Reads a batch of Futoshiki puzzles (T, then per puzzle: N K, the grid with
0 for empty cells, and K inequalities "r1 c1 r2 c2" meaning the first cell
is smaller than the second) and writes each solved grid.

In grading the batch is the only file in the input directory
($MAKEFUN_INPUT_DIR, else /input) and the answer goes to the matching
.out file in the output directory ($MAKEFUN_OUTPUT_DIR, else /output).
Run by hand with no input directory, it reads stdin and writes stdout,
so the brief's sample command works too.

Method: every cell keeps a bitmask of its possible values. A work queue
propagates three deductions to a fixed point: a cell reduced to one value
removes that value from its row and column; an inequality a < b removes
values <= min(a) from b and values >= max(b) from a (so bounds travel
through empty cells along inequality chains). On top of that, rows and
columns are scanned for hidden singles -- a value that fits in only one
cell of the unit is placed there -- but only units touched by a recent
change are rescanned. Search branches on the cell with the fewest
remaining values (MRV), trying values smallest first, copying the mask
list per branch. Per-size tables (peers, units, bound masks) are built
once and shared by every puzzle of that size in the batch.
"""

import os
import sys

_TABLES = {}


def tables(n):
    """Peers, units and bound masks for an n x n grid, built once."""
    t = _TABLES.get(n)
    if t is None:
        peers = []
        for r in range(n):
            for c in range(n):
                peers.append(tuple(
                    [r * n + cc for cc in range(n) if cc != c]
                    + [rr * n + c for rr in range(n) if rr != r]))
        units = ([tuple(r * n + c for c in range(n)) for r in range(n)]
                 + [tuple(r * n + c for r in range(n)) for c in range(n)])
        cell_units = [(i // n, n + i % n) for i in range(n * n)]
        full = (1 << n) - 1
        # above[v]: bits of values > v; below[v]: bits of values < v.
        above = [0] + [full & ~((1 << v) - 1) for v in range(1, n + 1)]
        below = [0] + [(1 << (v - 1)) - 1 for v in range(1, n + 1)]
        # Per-domain bound masks, indexed by the domain itself:
        # amin[d] keeps only values above d's smallest possible value,
        # bmax[d] only values below d's largest. Precomputing all
        # 2^n domains once replaces two bit_length calls per queue pop
        # in propagate(), which profiling showed as a hot spot.
        amin = [above[(d & -d).bit_length()] if d else 0
                for d in range(full + 1)]
        bmax = [below[d.bit_length()] for d in range(full + 1)]
        t = (peers, units, cell_units, amin, bmax, full)
        _TABLES[n] = t
    return t


def solve(n, givens, inequalities):
    """Return the solved grid as a flat list of values 1..n."""
    peers, units, cell_units, amin, bmax, full = tables(n)
    nn = n * n
    dom = [full] * nn
    greater = [[] for _ in range(nn)]  # greater[a]: cells that must exceed a
    smaller = [[] for _ in range(nn)]  # smaller[b]: cells that must be under b
    init = []
    for i, v in enumerate(givens):
        if v:
            dom[i] = 1 << (v - 1)
            init.append(i)
    for a, b in inequalities:
        greater[a].append(b)
        smaller[b].append(a)
        init.append(a)
        init.append(b)

    def propagate(dom, stack, changed):
        """Queue-driven deduction; appends every shrunk cell to changed."""
        inq = bytearray(nn)
        for i in stack:
            inq[i] = 1
        while stack:
            i = stack.pop()
            inq[i] = 0
            d = dom[i]
            if not d:
                return False
            # a < b: b must beat a's smallest possible value. The bound
            # mask is only looked up when the cell actually has such a
            # neighbour -- most cells sit in no inequality at all.
            am = amin[d] if greater[i] else 0
            for j in greater[i]:
                dj = dom[j]
                nd = dj & am
                if nd != dj:
                    if not nd:
                        return False
                    dom[j] = nd
                    changed.append(j)
                    if not inq[j]:
                        inq[j] = 1
                        stack.append(j)
            # a < b: a must stay under b's largest possible value.
            bm = bmax[d] if smaller[i] else 0
            for j in smaller[i]:
                dj = dom[j]
                nd = dj & bm
                if nd != dj:
                    if not nd:
                        return False
                    dom[j] = nd
                    changed.append(j)
                    if not inq[j]:
                        inq[j] = 1
                        stack.append(j)
            if d & (d - 1) == 0:  # single value: leave its row and column
                keep = ~d
                for p in peers[i]:
                    dp = dom[p]
                    if dp & d:
                        nd = dp & keep
                        if not nd:
                            return False
                        dom[p] = nd
                        changed.append(p)
                        if not inq[p]:
                            inq[p] = 1
                            stack.append(p)
        return True

    def hidden_singles(dom, changed):
        """Place values that fit in one cell of their row/column.

        Only units containing a changed cell can have gained a hidden
        single, so only those are scanned; assignments feed back into
        propagate() and the loop runs to a fixed point.
        """
        uinq = bytearray(2 * n)
        ustack = []
        for i in changed:
            for u in cell_units[i]:
                if not uinq[u]:
                    uinq[u] = 1
                    ustack.append(u)
        while ustack:
            assign = []
            while ustack:
                u = ustack.pop()
                uinq[u] = 0
                unit = units[u]
                once = 0
                twice = 0
                for i in unit:
                    d = dom[i]
                    twice |= once & d
                    once |= d
                if once != full:  # a value fits nowhere in this unit
                    return False
                singles = once & ~twice
                while singles:
                    bit = singles & -singles
                    singles ^= bit
                    for i in unit:
                        if dom[i] & bit:
                            if dom[i] != bit:
                                assign.append((i, bit))
                            break
            if not assign:
                return True
            stack = []
            changed = []
            for i, bit in assign:
                if not dom[i] & bit:
                    return False
                if dom[i] != bit:
                    dom[i] = bit
                    stack.append(i)
                    changed.append(i)
            if not stack:
                return True
            if not propagate(dom, stack, changed):
                return False
            for i in changed:
                for u in cell_units[i]:
                    if not uinq[u]:
                        uinq[u] = 1
                        ustack.append(u)
        return True

    def search(dom):
        best = -1
        best_count = 99
        best_dom = 0
        for i, d in enumerate(dom):
            c = d.bit_count()
            if 1 < c < best_count:
                best = i
                best_count = c
                best_dom = d
                if c == 2:  # cannot do better than two options
                    break
        if best < 0:
            return dom
        m = best_dom
        while m:
            bit = m & -m
            m ^= bit
            nd = dom.copy()
            nd[best] = bit
            changed = [best]
            if propagate(nd, [best], changed) and hidden_singles(nd, changed):
                result = search(nd)
                if result is not None:
                    return result
        return None

    changed = list(range(nn))
    if propagate(dom, init, changed) and hidden_singles(dom, changed):
        sol = search(dom)
        if sol is not None:
            return [d.bit_length() for d in sol]
    # The brief guarantees a unique solution; this is only a fallback so
    # the output still holds the right count of numbers.
    return [(d & -d).bit_length() if d else 1 for d in dom]


def run(data):
    nums = list(map(int, data.split()))
    if not nums:
        return b""
    pos = 1
    out_lines = []
    for _ in range(nums[0]):
        n = nums[pos]
        k = nums[pos + 1]
        pos += 2
        givens = nums[pos:pos + n * n]
        pos += n * n
        inequalities = []
        for _ in range(k):
            r1, c1, r2, c2 = nums[pos:pos + 4]
            pos += 4
            inequalities.append((r1 * n + c1, r2 * n + c2))
        sol = solve(n, givens, inequalities)
        for r in range(n):
            out_lines.append(" ".join(map(str, sol[r * n:(r + 1) * n])))
    return ("\n".join(out_lines) + "\n").encode()


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = [name for name in os.listdir(in_dir) if name.endswith(".in")]
    except OSError:
        names = []
    if not names:
        sys.stdout.buffer.write(run(sys.stdin.buffer.read()))
        return
    name = names[0]
    with open(os.path.join(in_dir, name), "rb") as f:
        result = run(f.read())
    out_path = os.path.join(out_dir, name[:-3] + ".out")
    try:
        with open(out_path, "wb") as f:
            f.write(result)
    except FileNotFoundError:
        os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(result)


if __name__ == "__main__":
    main()
