#!/usr/bin/env python3
"""Exact solver for the 4x4 sliding 15-puzzle.

For each board in the input file, writes the minimum number of
single-tile slides that solves it, one answer per line.

Method: A* search (bucket queue by f, deeper boards first within an f)
guided by the Manhattan distance plus additive pattern-database
corrections. The 15 tiles are partitioned into three groups of five in
two different ways. For each group, a table worked out beforehand gives,
for every arrangement of the group's tiles and the blank, the fewest
moves of that group's tiles needed to bring them home, minus the group's
Manhattan distance. The two partitions' corrections are summed within a
partition and the larger sum is used. The heuristic never overshoots the
true number of moves and is consistent, so the first time the search
reaches the solved board, its move count is the minimum: every answer is
proven by the search itself.

Tables live in tables.txt (base64 LZMA) and are unpacked once per run.
Boards are packed into one integer, one nibble per cell, and the
heuristic is updated incrementally: sliding one tile changes only that
tile's group correction in each partition.

Grader mode: read the single /input/<id>.in file, write /output/<id>.out.
Otherwise read boards from standard input and write to standard output.
"""

import base64
import lzma
import os
import sys

# Two partitions of the tiles into three groups of five.
PARTITIONS = (
    ((1, 2, 5, 6, 9), (3, 4, 7, 8, 12), (10, 11, 13, 14, 15)),
    ((1, 2, 3, 5, 6), (9, 10, 13, 14, 15), (4, 7, 8, 11, 12)),
)
TABLE_SIZE = 5765760  # arrangements of 5 tiles + blank: P(16, 6)

NEIGH = []
for _c in range(16):
    _r, _col = divmod(_c, 4)
    _ns = []
    if _r > 0:
        _ns.append(_c - 4)
    if _r < 3:
        _ns.append(_c + 4)
    if _col > 0:
        _ns.append(_c - 1)
    if _col < 3:
        _ns.append(_c + 1)
    NEIGH.append(tuple((n, 4 * n) for n in _ns))
SHIFT = [4 * i for i in range(16)]
MANH = [0] * 256
for _t in range(1, 16):
    for _p in range(16):
        MANH[_t * 16 + _p] = abs((_t - 1) // 4 - _p // 4) + abs((_t - 1) % 4 - _p % 4)
GOAL = sum((c + 1) << (4 * c) for c in range(15))

# tile -> (group in partition 0, index shift, group in partition 1, shift)
TILE_INFO = [None] * 16
for _t in range(1, 16):
    _info = []
    for _part in PARTITIONS:
        for _gi, _group in enumerate(_part):
            if _t in _group:
                _info.append((_gi, 4 * (_group.index(_t) + 1)))
    TILE_INFO[_t] = (_info[0][0], _info[0][1], _info[1][0], _info[1][1])


def load_tables():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "tables.txt"), "rb") as fh:
        blob = lzma.decompress(base64.b64decode(fh.read()))
    tables = []
    for pi in range(2):
        part = []
        for gi in range(3):
            start = (pi * 3 + gi) * TABLE_SIZE
            part.append(blob[start:start + TABLE_SIZE])
        tables.append(part)
    return tables


def rank_delta(table, idx):
    """Pattern-database correction for one group.

    idx packs the blank and the five tile positions, one nibble each
    (blank lowest). The table is indexed by the rank of the arrangement
    (tile positions first, blank last) among all P(16, 6) arrangements.
    """
    b = idx & 15
    p0 = (idx >> 4) & 15
    p1 = (idx >> 8) & 15
    p2 = (idx >> 12) & 15
    p3 = (idx >> 16) & 15
    p4 = (idx >> 20) & 15
    r = p0 * 360360
    r += (p1 - (p0 < p1)) * 24024
    r += (p2 - (p0 < p2) - (p1 < p2)) * 1716
    r += (p3 - (p0 < p3) - (p1 < p3) - (p2 < p3)) * 132
    r += (p4 - (p0 < p4) - (p1 < p4) - (p2 < p4) - (p3 < p4)) * 11
    r += b - (p0 < b) - (p1 < b) - (p2 < b) - (p3 < b) - (p4 < b)
    return table[r]


class Solver:
    def __init__(self, tables):
        self.tables = tables
        self.caches = [[{} for _ in range(3)] for _ in range(2)]

    def delta(self, pi, gi, idx):
        cache = self.caches[pi][gi]
        d = cache.get(idx)
        if d is None:
            d = rank_delta(self.tables[pi][gi], idx)
            if len(cache) < 800000:
                cache[idx] = d
        return d

    def solve(self, cells):
        board = 0
        pos = [0] * 16
        for cell, t in enumerate(cells):
            board |= t << SHIFT[cell]
            pos[t] = cell
        blank = pos[0]
        manh = sum(MANH[t * 16 + pos[t]] for t in range(1, 16))
        idx = []
        ds = []
        for pi, part in enumerate(PARTITIONS):
            d = 0
            for gi, group in enumerate(part):
                v = blank
                for slot, t in enumerate(group):
                    v |= pos[t] << (4 * (slot + 1))
                idx.append(v)
                d += self.delta(pi, gi, v)
            ds.append(d)
        if board == GOAL:
            return 0
        ta, tb = self.tables
        ca, cb = self.caches
        h0 = manh + (ds[0] if ds[0] > ds[1] else ds[1])
        buckets = {h0 * 256: [(board, blank, manh, idx[0], idx[1], idx[2],
                                idx[3], idx[4], idx[5], ds[0], ds[1], 0)]}
        cur = h0 * 256
        best = {board: 0}
        while buckets:
            bucket = buckets.get(cur)
            if not bucket:
                if bucket is not None:
                    del buckets[cur]
                cur += 1
                continue
            board, blank, manh, i0, i1, i2, i3, i4, i5, ds0, ds1, g = bucket.pop()
            if best.get(board) != g:
                continue
            if board == GOAL:
                return g
            ng = g + 1
            sh_blank = SHIFT[blank]
            for nb, sh_nb in NEIGH[blank]:
                tile = (board >> sh_nb) & 15
                nboard = board + (tile << sh_blank) - (tile << sh_nb)
                if best.get(nboard, 99) <= ng:
                    continue
                ga, sha, gb, shb = TILE_INFO[tile]
                j0 = (i0 & ~15) | nb
                j1 = (i1 & ~15) | nb
                j2 = (i2 & ~15) | nb
                j3 = (i3 & ~15) | nb
                j4 = (i4 & ~15) | nb
                j5 = (i5 & ~15) | nb
                if ga == 0:
                    old, j0 = i0, (j0 & ~(15 << sha)) | (blank << sha)
                    new = j0
                elif ga == 1:
                    old, j1 = i1, (j1 & ~(15 << sha)) | (blank << sha)
                    new = j1
                else:
                    old, j2 = i2, (j2 & ~(15 << sha)) | (blank << sha)
                    new = j2
                cache = ca[ga]
                d_old = cache.get(old)
                if d_old is None:
                    d_old = rank_delta(ta[ga], old)
                    cache[old] = d_old
                d_new = cache.get(new)
                if d_new is None:
                    d_new = rank_delta(ta[ga], new)
                    if len(cache) < 800000:
                        cache[new] = d_new
                nds0 = ds0 - d_old + d_new
                if gb == 0:
                    old, j3 = i3, (j3 & ~(15 << shb)) | (blank << shb)
                    new = j3
                elif gb == 1:
                    old, j4 = i4, (j4 & ~(15 << shb)) | (blank << shb)
                    new = j4
                else:
                    old, j5 = i5, (j5 & ~(15 << shb)) | (blank << shb)
                    new = j5
                cache = cb[gb]
                d_old = cache.get(old)
                if d_old is None:
                    d_old = rank_delta(tb[gb], old)
                    cache[old] = d_old
                d_new = cache.get(new)
                if d_new is None:
                    d_new = rank_delta(tb[gb], new)
                    if len(cache) < 800000:
                        cache[new] = d_new
                nds1 = ds1 - d_old + d_new
                nmanh = manh + MANH[tile * 16 + blank] - MANH[tile * 16 + nb]
                best[nboard] = ng
                nf = ng + nmanh + (nds0 if nds0 > nds1 else nds1)
                key = nf * 256 - ng
                if key < cur:
                    cur = key
                node = (nboard, nb, nmanh, j0, j1, j2, j3, j4, j5, nds0, nds1, ng)
                bkt = buckets.get(key)
                if bkt is None:
                    buckets[key] = [node]
                else:
                    bkt.append(node)
        raise ValueError("unsolvable board")


def solve_text(text, solver):
    nums = [int(x) for x in text.split()]
    answers = []
    for i in range(0, len(nums) - 15, 16):
        answers.append(str(solver.solve(nums[i:i + 16])))
    return "".join(a + "\n" for a in answers)


def main():
    solver = Solver(load_tables())
    names = []
    try:
        names = sorted(n for n in os.listdir("/input") if n.endswith(".in"))
    except OSError:
        names = []
    if names:
        name = names[0]
        with open(os.path.join("/input", name), "r", encoding="utf-8") as fh:
            text = fh.read()
        os.makedirs("/output", exist_ok=True)
        out_path = os.path.join("/output", name[:-3] + ".out")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(solve_text(text, solver))
    else:
        sys.stdout.write(solve_text(sys.stdin.read(), solver))


if __name__ == "__main__":
    main()
