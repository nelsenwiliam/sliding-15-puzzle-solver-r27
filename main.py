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
Every correction is even, so the stored form halves each value and
packs two per byte; that keeps the file under the 1 MiB entry cap
while decompressing faster than the plain form did.
Boards are packed into one integer, one nibble per cell, and the
heuristic is updated incrementally: sliding one tile changes only that
tile's group correction in each partition.

Grader mode: read the single /input/<id>.in file, write /output/<id>.out.
Otherwise read boards from standard input and write to standard output.
"""

import base64
import gc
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

# Per-node heuristic state is packed into one integer ("dpack"):
# bits 0-5 and 6-11 hold the two partitions' correction sums, and
# bits 12+5*i .. 16+5*i hold group i's own correction (each <= 10).
# When a tile slides, its group's correction changes by diff, so the
# child's dpack is dpack + diff * multiplier, where the multiplier has
# a 1 at the partition-sum field and a 1 at the group's own field.
# Neither field can underflow (the sum is at least the old correction),
# so the packed addition never borrows into a neighbouring field.
#
# tile -> (group in partition 0, index shift, group in partition 1,
#          index shift, dpack multiplier 0, dpack multiplier 1,
#          dpack shift of its group-0 correction, likewise group-1)
TILE_INFO = [None] * 16
for _t in range(1, 16):
    _info = []
    for _pi, _part in enumerate(PARTITIONS):
        for _gi, _group in enumerate(_part):
            if _t in _group:
                _dshift = 12 + 5 * (_pi * 3 + _gi)
                # Index shift is within the tile-only pack (see solve):
                # a group's five tile positions, one nibble each, with
                # no blank nibble -- the blank is known separately, so
                # sliding a tile leaves the other four groups' packs
                # untouched instead of rewriting a blank nibble in all
                # six packs for every child.
                _info.append((_gi, 4 * _group.index(_t),
                              (1 << (6 * _pi)) + (1 << _dshift), _dshift))
    TILE_INFO[_t] = (_info[0][0], _info[0][1], _info[1][0], _info[1][1],
                     _info[0][2], _info[1][2], _info[0][3], _info[1][3])

# Everything the inner loop needs for sliding `tile` from cell nb into
# the blank at cell blank, precomputed per (tile, blank, nb) and
# indexed by tile << 8 | blank << 4 | nb:
#   (group0, pack mask0, blank << shift0, group1, pack mask1,
#    blank << shift1, dpack multiplier0, dpack multiplier1,
#    dpack shift0, dpack shift1, Manhattan-distance change,
#    ipack delta0, ipack delta1, ipack group shift0, group shift1)
# Only adjacent (blank, nb) pairs are ever looked up.
#
# A node's six group packs ride in one integer ("ipack"), group i at
# bits 20*i .. 20*i+19. Sliding a tile changes one nibble in each of
# its two groups (the tile's position nb becomes blank), so the
# child's ipack is ipack + delta0 + delta1 with the deltas above.
# That shrinks a node from an 11-tuple to a 6-tuple.
TILE_MOVE = [None] * 4096
for _t in range(1, 16):
    _ga, _sha, _gb, _shb, _ma, _mb, _dsha, _dshb = TILE_INFO[_t]
    for _blank in range(16):
        for _nb, _sh_nb in NEIGH[_blank]:
            TILE_MOVE[(_t << 8) | (_blank << 4) | _nb] = (
                _ga, ~(15 << _sha), _blank << _sha,
                _gb, ~(15 << _shb), _blank << _shb,
                _ma, _mb, _dsha, _dshb,
                MANH[_t * 16 + _blank] - MANH[_t * 16 + _nb],
                (_blank - _nb) << (20 * _ga + _sha),
                (_blank - _nb) << (20 * (3 + _gb) + _shb),
                20 * _ga, 20 * (3 + _gb))

# Each delta cache is capped well below the point where the six dicts
# could threaten the grader's 512 MB: at this cap they hold at most
# 1.2M entries in total (well under 100 MB). Measured on the dev
# set, raising the cap from 40k to 200k cut total search time from
# ~5.5 s to ~4.9 s; 1M gave nothing further. (The original cap was
# 800k per cache with an uncapped parent insert on top.)
CACHE_CAP = 200000


def load_tables():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "tables.txt"), "rb") as fh:
        comp = base64.b64decode(fh.read())
    # Decompress one table at a time straight into its final bytes
    # object to keep peak RSS down. Each table is stored halved and
    # nibble-packed (see the module docstring), so it unpacks to
    # TABLE_SIZE // 2 bytes.
    decomp = lzma.LZMADecompressor()
    tables = []
    data = comp
    for pi in range(2):
        part = []
        for gi in range(3):
            part.append(decomp.decompress(data, TABLE_SIZE // 2))
            data = b""
        tables.append(part)
    return tables


# First three terms of the rank formula below, precomputed for every
# (p0, p1, p2) triple and indexed by (idx >> 4) & 4095. This is the
# hottest arithmetic in the solver (once per cache miss); the table
# measured ~10% faster than computing those terms inline.
RANK_HEAD = [0] * 4096
for _p0 in range(16):
    for _p1 in range(16):
        for _p2 in range(16):
            RANK_HEAD[_p0 | (_p1 << 4) | (_p2 << 8)] = (
                _p0 * 360360
                + (_p1 - (_p0 < _p1)) * 24024
                + (_p2 - (_p0 < _p2) - (_p1 < _p2)) * 1716)


def rank_delta(table, idx):
    """Pattern-database correction for one group.

    idx packs the blank and the five tile positions, one nibble each
    (blank lowest). The table is indexed by the rank of the arrangement
    (tile positions first, blank last) among all P(16, 6) arrangements.
    The search loop inlines this same computation on cache misses.
    """
    b = idx & 15
    p0 = (idx >> 4) & 15
    p1 = (idx >> 8) & 15
    p2 = (idx >> 12) & 15
    p3 = (idx >> 16) & 15
    p4 = (idx >> 20) & 15
    r = RANK_HEAD[(idx >> 4) & 4095]
    r += (p3 - (p0 < p3) - (p1 < p3) - (p2 < p3)) * 132
    r += (p4 - (p0 < p4) - (p1 < p4) - (p2 < p4) - (p3 < p4)) * 11
    r += b - (p0 < b) - (p1 < b) - (p2 < b) - (p3 < b) - (p4 < b)
    return ((table[r >> 1] >> (4 - 4 * (r & 1))) & 15) * 2


class Solver:
    def __init__(self, tables):
        self.tables = tables
        self.caches = [[{} for _ in range(3)] for _ in range(2)]

    def delta(self, pi, gi, idx):
        cache = self.caches[pi][gi]
        d = cache.get(idx)
        if d is None:
            d = rank_delta(self.tables[pi][gi], idx)
            if len(cache) < CACHE_CAP:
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
        ds = []
        dpack = 0
        ipack = 0
        for pi, part in enumerate(PARTITIONS):
            d = 0
            for gi, group in enumerate(part):
                # Tile-only pack: five positions, one nibble each.
                # The cache/table key adds the blank as low nibble.
                v = 0
                for slot, t in enumerate(group):
                    v |= pos[t] << (4 * slot)
                ipack |= v << (20 * (pi * 3 + gi))
                dv = self.delta(pi, gi, (v << 4) | blank)
                dpack |= dv << (12 + 5 * (pi * 3 + gi))
                d += dv
            ds.append(d)
        if board == GOAL:
            return 0
        dpack |= ds[0] | (ds[1] << 6)
        ta, tb = self.tables
        ca, cb = self.caches
        # Local bindings for everything the inner loop touches: this
        # loop runs hundreds of thousands of times per hard board.
        neigh = NEIGH
        tile_move = TILE_MOVE
        shift = SHIFT
        head = RANK_HEAD
        cap = CACHE_CAP
        h0 = manh + (ds[0] if ds[0] > ds[1] else ds[1])
        # The node's second field packs blank | previous_blank << 4
        # (previous_blank 16 at the root): sliding straight back to
        # the previous blank only revisits the parent at g + 1, so
        # that neighbour is skipped without a board/dict check.
        #
        # Buckets are a plain list indexed by key - base, where
        # key = f * 256 - g (deeper boards first within an f) and
        # base = h0 * 256 - 256. Consistent h means no child has
        # f < h0, and g <= f <= 80ish, so key - base is never
        # negative; the list grows on demand at the high end.
        base = h0 * 256 - 256
        buckets = [None] * 1024
        buckets[256] = [(board, blank | 256, manh, ipack, dpack, 0)]
        cur = 256
        best = {board: 0}
        best_get = best.get
        while cur < len(buckets):
            bucket = buckets[cur]
            if not bucket:
                cur += 1
                continue
            board, blankp, manh, ipack, dpack, g = bucket.pop()
            if best_get(board) != g:
                continue
            if board == GOAL:
                return g
            ng = g + 1
            blank = blankp & 15
            prev_blank = blankp >> 4
            ds0 = dpack & 63
            ds1 = (dpack >> 6) & 63
            sh_blank = shift[blank]
            for nb, sh_nb in neigh[blank]:
                if nb == prev_blank:
                    continue
                tile = (board >> sh_nb) & 15
                nboard = board + (tile << sh_blank) - (tile << sh_nb)
                if best_get(nboard, 99) <= ng:
                    continue
                if nboard == GOAL:
                    # The parent was popped in f order and this child
                    # has f == ng, so no frontier node can lead to the
                    # goal in fewer than ng moves (consistent h).
                    return ng
                (ga, maska, blanka, gb, maskb, blankb, ma, mb,
                 dsha, dshb, mdelta, idelta0, idelta1,
                 gsha, gshb) = tile_move[(tile << 8) | (blank << 4) | nb]
                # Only the slid tile's two groups change their pack;
                # extract those two packs from ipack for the cache key.
                j = ((ipack >> gsha) & 1048575 & maska) | blanka
                new = (j << 4) | nb
                # The parent's own group correction rides in dpack, so
                # only the child's correction needs a cache lookup.
                # (The old code also looked up -- and inserted, with
                # no cap at all -- the parent's correction per child.)
                cache = ca[ga]
                d_new = cache.get(new)
                if d_new is None:
                    # rank_delta inlined (see its docstring).
                    b_ = new & 15
                    p0 = (new >> 4) & 15
                    p1 = (new >> 8) & 15
                    p2 = (new >> 12) & 15
                    p3 = (new >> 16) & 15
                    p4 = (new >> 20) & 15
                    r = head[(new >> 4) & 4095]
                    r += (p3 - (p0 < p3) - (p1 < p3) - (p2 < p3)) * 132
                    r += (p4 - (p0 < p4) - (p1 < p4) - (p2 < p4)
                          - (p3 < p4)) * 11
                    r += b_ - (p0 < b_) - (p1 < b_) - (p2 < b_) \
                        - (p3 < b_) - (p4 < b_)
                    d_new = ((ta[ga][r >> 1] >> (4 - 4 * (r & 1))) & 15) * 2
                    if len(cache) < cap:
                        cache[new] = d_new
                diff0 = d_new - ((dpack >> dsha) & 31)
                nds0 = ds0 + diff0
                j = ((ipack >> gshb) & 1048575 & maskb) | blankb
                new = (j << 4) | nb
                cache = cb[gb]
                d_new = cache.get(new)
                if d_new is None:
                    b_ = new & 15
                    p0 = (new >> 4) & 15
                    p1 = (new >> 8) & 15
                    p2 = (new >> 12) & 15
                    p3 = (new >> 16) & 15
                    p4 = (new >> 20) & 15
                    r = head[(new >> 4) & 4095]
                    r += (p3 - (p0 < p3) - (p1 < p3) - (p2 < p3)) * 132
                    r += (p4 - (p0 < p4) - (p1 < p4) - (p2 < p4)
                          - (p3 < p4)) * 11
                    r += b_ - (p0 < b_) - (p1 < b_) - (p2 < b_) \
                        - (p3 < b_) - (p4 < b_)
                    d_new = ((tb[gb][r >> 1] >> (4 - 4 * (r & 1))) & 15) * 2
                    if len(cache) < cap:
                        cache[new] = d_new
                diff1 = d_new - ((dpack >> dshb) & 31)
                nds1 = ds1 + diff1
                nmanh = manh + mdelta
                best[nboard] = ng
                nf = ng + nmanh + (nds0 if nds0 > nds1 else nds1)
                key = nf * 256 - ng - base
                if key < cur:
                    cur = key
                elif key >= len(buckets):
                    buckets.extend([None] * (key - len(buckets) + 1024))
                node = (nboard, nb | (blank << 4), nmanh,
                        ipack + idelta0 + idelta1,
                        dpack + diff0 * ma + diff1 * mb, ng)
                bkt = buckets[key]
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
    # The search allocates millions of tuples/dicts/lists but creates
    # no reference cycles, so refcounting alone reclaims everything
    # and cyclic GC only adds pauses (measured ~1-2% on p5-longest).
    gc.disable()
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
