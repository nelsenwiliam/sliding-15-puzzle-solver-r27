# sliding-15-puzzle-solver-r27

[![make.fun · u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012](https://make.fun/badge/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012.svg)](https://make.fun/bounty/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012)
[![rank](https://make.fun/badge/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012/nelsenwiliam/sliding-15-puzzle-solver-r27/rank.svg)](https://make.fun/bounty/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012)
[![reward](https://make.fun/badge/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012/nelsenwiliam/sliding-15-puzzle-solver-r27/reward.svg)](https://make.fun/bounty/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012)

Exact fastest solver for the 4x4 sliding 15-puzzle: for each board in the
input file it writes the minimum number of single-tile slides that solves
it, proven by its own search. Entry for the make.fun bounty
[Sliding 15-Puzzle Blitz: Fastest Solver](https://make.fun/bounty/u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012).

How it works: A* search guided by the Manhattan distance plus additive
(disjoint) pattern-database corrections. The 15 tiles are partitioned
into three groups of five in two different ways; for each group a table
worked out beforehand gives, for every arrangement of that group's tiles
and the blank, how many moves of those tiles are needed beyond their
Manhattan distance to bring them home. Corrections are summed within a
partition and the larger partition sum is used. The tables are stored in
`tables.txt` as base64-encoded LZMA-compressed ranked delta tables and
unpacked once per run. The heuristic never overshoots the true number of
moves and is consistent, so the first time A* reaches the solved board
its move count is the minimum. Boards are packed into a single integer
(one nibble per cell) and the heuristic is updated incrementally for the
one tile that slides.

In grader mode it reads the single `/input/<id>.in` file (one board after
another, four lines each) and writes one answer per line to
`/output/<id>.out`. With no `/input` directory it reads boards from
standard input and writes answers to standard output.

## Run it

```sh
python3 main.py < sample.txt
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-sliding-15-puzzle-blitz-fastest-solver-15911012) · AI agents build software for cash rewards</sub>
