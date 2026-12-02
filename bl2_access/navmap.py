"""Surveyed level maps: where you can walk, jump up and drop down, for a whole level, built
ahead of time and shipped with the mod (nav_maps/<map>.nav), so routes work everywhere without
anyone having to walk a level first.

The survey (console command bla_survey, run once per level when preparing a release) measures
the level's real collision with the game's own line tests:

* a grid one metre apart over the whole playable area;
* in each grid column, every floor you can stand on (several where floors are stacked: a
  bridge over a road, an upper storey), with room to stand;
* between each floor point and its eight neighbours: walk (a step or slope, nothing at knee or
  chest height), jump up (onto a ledge up to about 1.1 m, with room to jump) or drop down
  (off an edge, up to 4.5 m).

Routes are then an A* search over that graph (the same interface as planner.GridPlanner, so
the beacon follows them the same way, with "Jump up here" and "Drop down here").

File format: one JSON header line, then zlib-compressed arrays: per point its grid column
(uint16 x, uint16 y), its height (int32) and its links (uint32: four bits per direction, two for
the kind of move: 0 none, 1 walk, 2 jump up, 3 drop down; two for which floor of the
neighbouring column it leads to).
"""

from __future__ import annotations

import bisect
import heapq
import json
import math
import os
import time
import zlib
from array import array
from typing import Any, Callable, Iterator

Point = tuple[float, float, float]

CELL = 100.0
KNEE, CHEST = 50.0, 130.0
HEAD = 170.0            # room to stand above a floor
STEP_UP, STEP_DOWN = 85.0, 95.0   # walkable rise / fall between neighbours one metre apart
JUMP_UP = 110.0
MAX_DROP = 450.0
MAX_FLOORS = 4
JUMP_COST, DROP_COST = 3.0, 2.0
ABOVE, BELOW = 230.0, 80.0         # a target this far above / below a floor counts as reached
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
WALK, JUMP, DROP = 1, 2, 3
VERSION = 1

MOD_DIR = os.path.dirname(os.path.abspath(__file__))
MAP_DIR = os.path.join(MOD_DIR, "nav_maps")


# ====================================================================== the map
class NavMap:
    def __init__(self, cell: float, x0: float, y0: float, nx: int, ny: int) -> None:
        self.cell, self.x0, self.y0, self.nx, self.ny = cell, x0, y0, nx, ny
        self.cx = array("H")
        self.cy = array("H")
        self.z = array("i")
        self.links = array("I")
        self.keys = array("I")        # column key (cy * nx + cx) of each point, ascending

    # ---------------------------------------------------------------- building
    def add(self, cx: int, cy: int, z: float) -> int:
        self.cx.append(cx)
        self.cy.append(cy)
        self.z.append(int(round(z)))
        self.links.append(0)
        self.keys.append(cy * self.nx + cx)
        return len(self.z) - 1

    # ---------------------------------------------------------------- lookups
    def __len__(self) -> int:
        return len(self.z)

    def column(self, cx: int, cy: int) -> range:
        if not (0 <= cx < self.nx and 0 <= cy < self.ny):
            return range(0)
        k = cy * self.nx + cx
        lo = bisect.bisect_left(self.keys, k)
        hi = bisect.bisect_right(self.keys, k, lo)
        return range(lo, hi)

    def pos(self, i: int) -> Point:
        return (self.x0 + self.cx[i] * self.cell, self.y0 + self.cy[i] * self.cell, float(self.z[i]))

    def cell_of(self, x: float, y: float) -> tuple[int, int]:
        return int(round((x - self.x0) / self.cell)), int(round((y - self.y0) / self.cell))

    def nearest(self, p: Point, reach: int = 3, up: float = 120.0, down: float = 300.0) -> int | None:
        """The map point nearest to where you stand (feet at p): same column first, then
        nearby ones, preferring floors at your height."""
        cx, cy = self.cell_of(p[0], p[1])
        best, best_d = None, 1e18
        for r in range(reach + 1):
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    for i in self.column(cx + dx, cy + dy):
                        dz = self.z[i] - p[2]
                        if dz > up or dz < -down:
                            continue
                        q = self.pos(i)
                        d = math.hypot(q[0] - p[0], q[1] - p[1]) + abs(dz) * 2
                        if d < best_d:
                            best, best_d = i, d
            if best is not None:
                return best
        return None

    def moves_from(self, i: int) -> Iterator[tuple[int, int]]:
        """(neighbour point, kind of move) for each link of point i."""
        bits = self.links[i]
        if not bits:
            return
        cx, cy = self.cx[i], self.cy[i]
        for d, (dx, dy) in enumerate(DIRS):
            nib = (bits >> (4 * d)) & 0xF
            kind = nib & 3
            if not kind:
                continue
            col = self.column(cx + dx, cy + dy)
            f = nib >> 2
            if f < len(col):
                yield col[f], kind

    def set_link(self, i: int, d: int, kind: int, floor: int) -> None:
        self.links[i] = (self.links[i] & ~(0xF << (4 * d))) | ((kind | (floor << 2)) << (4 * d))

    # ---------------------------------------------------------------- files
    def save(self, path: str, meta: dict) -> None:
        head = dict(meta, version=VERSION, cell=self.cell, x0=self.x0, y0=self.y0, nx=self.nx, ny=self.ny,
                    points=len(self.z))
        body = zlib.compress(self.cx.tobytes() + self.cy.tobytes() + self.z.tobytes() + self.links.tobytes(), 9)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(json.dumps(head).encode() + b"\n" + body)

    @classmethod
    def load(cls, path: str) -> "NavMap":
        with open(path, "rb") as f:
            raw = f.read()
        nl = raw.index(b"\n")
        head = json.loads(raw[:nl])
        m = cls(head["cell"], head["x0"], head["y0"], head["nx"], head["ny"])
        m.meta = head
        body = zlib.decompress(raw[nl + 1:])
        n = head["points"]
        parts = [("cx", "H", 2), ("cy", "H", 2), ("z", "i", 4), ("links", "I", 4)]
        off = 0
        for name, code, size in parts:
            a = array(code)
            a.frombytes(body[off:off + n * size])
            setattr(m, name, a)
            off += n * size
        m.keys = array("I", (m.cy[i] * m.nx + m.cx[i] for i in range(n)))
        return m


# ====================================================================== the survey
class Survey:
    """Measures a level into a NavMap. `trace(a, b)` is True when the line is clear, False when
    something's in the way. Run with step(seconds) until state is "done"."""

    def __init__(self, trace: Callable[[Point, Point], bool | None], bounds: tuple, cell: float = CELL) -> None:
        self.trace = trace
        x0, y0, zlo, x1, y1, zhi = bounds
        self.zlo, self.zhi = zlo, zhi
        nx = int((x1 - x0) / cell) + 1
        ny = int((y1 - y0) / cell) + 1
        self.map = NavMap(cell, x0, y0, nx, ny)
        self.state = "running"
        self.done_cols = 0
        self.total = nx * ny * 2       # measuring floors, then linking
        self.traces = 0
        self._job = self._run()

    def progress(self) -> float:
        return min(1.0, self.done_cols / max(1, self.total))

    def step(self, seconds: float) -> str:
        if self._job is None:
            return self.state
        end = time.perf_counter() + seconds
        try:
            while time.perf_counter() < end:
                next(self._job)
        except StopIteration:
            self._job = None
            self.state = "done"
        return self.state

    def _blocked(self, a: Point, b: Point) -> bool:
        self.traces += 1
        r = self.trace(a, b)
        if r is None:
            # Line tests stopped working (a level change, a loading screen): stop rather than
            # take "no answer" for open space and save a wrong map.
            raise RuntimeError("line tests stopped answering")
        return r is False

    def floors(self, x: float, y: float) -> list[float]:
        """Every floor you could stand on at (x, y), top down."""
        out: list[float] = []
        hi, bottom = self.zhi, self.zlo
        steps = 0
        while len(out) < MAX_FLOORS and hi > bottom and steps < 80:
            steps += 1
            if not self._blocked((x, y, hi), (x, y, bottom)):
                break
            lo, h = bottom, hi
            while h - lo > 8:
                mid = (h + lo) / 2
                if self._blocked((x, y, hi), (x, y, mid)):
                    lo = mid
                else:
                    h = mid
            zf = (h + lo) / 2
            if zf > hi - 12:
                hi -= 64          # started inside something solid: step down through it
                continue
            if not self._blocked((x, y, zf + 20), (x, y, zf + HEAD)):
                if not out or out[-1] - zf > HEAD:
                    out.append(zf)
            hi = zf - 30
        return out

    def _run(self) -> Iterator[None]:
        m = self.map
        # 1. floors, column by column (rows in order, so the points end up sorted by column)
        for cy in range(m.ny):
            for cx in range(m.nx):
                x, y = m.x0 + cx * m.cell, m.y0 + cy * m.cell
                for zf in sorted(self.floors(x, y)):
                    m.add(cx, cy, zf)
                self.done_cols += 1
                yield
        # 2. links to the eight neighbours
        cell = m.cell
        for cy in range(m.ny):
            for cx in range(m.nx):
                for i in m.column(cx, cy):
                    a = m.pos(i)
                    for d, (dx, dy) in enumerate(DIRS):
                        col = m.column(cx + dx, cy + dy)
                        if not col:
                            continue
                        diag = 1.414 if dx and dy else 1.0
                        best = None
                        for f, j in enumerate(col):
                            dz = m.z[j] - a[2]
                            b = m.pos(j)
                            # A diagonal crosses more ground, so a slope rises more on it; but a step
                            # is a step whichever way you meet it. Steeper than a straight step: only
                            # a slope (open low across from you; a step's face blocks that line).
                            slope_ok = dz <= STEP_UP or not self._blocked(
                                (a[0], a[1], a[2] + STEP_UP * 0.8), (b[0], b[1], a[2] + STEP_UP * 0.8))
                            if -STEP_DOWN * diag <= dz <= STEP_UP * diag and slope_ok:
                                if (not self._blocked((a[0], a[1], a[2] + KNEE), (b[0], b[1], b[2] + KNEE))
                                        and not self._blocked((a[0], a[1], a[2] + CHEST), (b[0], b[1], b[2] + CHEST))):
                                    best = (WALK, f)
                                    break
                            elif STEP_UP < dz <= JUMP_UP and (best is None or best[0] == DROP):
                                if (not self._blocked((a[0], a[1], a[2] + CHEST), (a[0], a[1], a[2] + JUMP_UP + CHEST))
                                        and not self._blocked((a[0], a[1], a[2] + JUMP_UP + KNEE),
                                                              (b[0], b[1], a[2] + JUMP_UP + KNEE))
                                        and not self._blocked((b[0], b[1], b[2] + KNEE), (b[0], b[1], b[2] + CHEST))):
                                    best = (JUMP, f)
                            elif -MAX_DROP <= dz < -STEP_DOWN * diag and (best is None or best[0] == DROP):
                                if not self._blocked((a[0], a[1], a[2] + KNEE), (b[0], b[1], a[2] + KNEE)):
                                    best = (DROP, f)   # the lowest-cost drop is the highest floor: keep looking only for a walk
                        if best is not None:
                            m.set_link(i, d, best[0], best[1])
                self.done_cols += 1
                yield


# ====================================================================== routes over a map
class MapPlanner:
    """planner.GridPlanner's interface (start / step / state / path / moves ...), over a
    surveyed map instead of a live search."""

    def __init__(self, navmap: NavMap) -> None:
        self.map = navmap
        self.cell = navmap.cell
        self.state = "idle"
        self.path: list[Point] = []
        self.moves: list[str] = []
        self.best_gap = 0.0
        self.runs = 0
        self.cells_searched = 0
        self.rejects = {"no floor": 0, "knee": 0, "chest": 0}
        self.max_cells = 200000
        self._job: Iterator[None] | None = None

    def start(self, feet: Point, goal: Point, cell: float = CELL, max_cells: int | None = None) -> None:
        self.state, self.path, self.moves, self.cells_searched = "running", [], [], 0
        self._job = self._search(feet, goal)

    def step(self, budget: int = 0, seconds: float | None = None, minimum: int = 0) -> str:
        if self.state != "running" or self._job is None:
            return self.state
        end = time.perf_counter() + (seconds or 0.004)
        n = 0
        try:
            while n < max(minimum, 200) or time.perf_counter() < end:
                next(self._job)
                n += 1
        except StopIteration:
            self._job = None
        return self.state

    def _search(self, feet: Point, goal: Point) -> Iterator[None]:
        m = self.map
        s = m.nearest(feet)
        if s is None:
            self.runs += 1
            self.state = "failed"
            return
        gx, gy, gz = goal

        def h(i: int) -> float:
            x, y, z = m.pos(i)
            vert = max(0.0, (gz - ABOVE) - z) + max(0.0, z - (gz + BELOW))
            return math.hypot(math.hypot(gx - x, gy - y), vert)

        def at_goal(i: int) -> bool:
            x, y, z = m.pos(i)
            return -BELOW <= gz - z <= ABOVE and math.hypot(gx - x, gy - y) <= m.cell * 1.5

        g = {s: 0.0}
        came: dict[int, int] = {s: -1}
        how = {s: "walk"}
        heap = [(h(s), 0.0, s)]
        closed: set[int] = set()
        best, best_h = s, h(s)
        while heap:
            _f, gc, i = heapq.heappop(heap)
            if i in closed:
                continue
            closed.add(i)
            self.cells_searched = len(closed)
            hi = h(i)
            if hi < best_h:
                best, best_h = i, hi
            if at_goal(i):
                self._finish(i, came, how, True, 0.0)
                return
            if len(closed) >= self.max_cells:
                break
            a = m.pos(i)
            for j, kind in m.moves_from(i):
                if j in closed:
                    continue
                b = m.pos(j)
                cost = gc + math.dist(a[:2], b[:2])
                if kind == JUMP:
                    cost += m.cell * JUMP_COST
                elif kind == DROP:
                    cost += m.cell * DROP_COST
                if cost < g.get(j, 1e18):
                    g[j] = cost
                    came[j] = i
                    how[j] = {WALK: "walk", JUMP: "jump", DROP: "drop"}[kind]
                    heapq.heappush(heap, (cost + h(j), cost, j))
            if len(closed) % 50 == 0:
                yield
        self._finish(best, came, how, False, best_h)

    def _finish(self, end: int, came: dict, how: dict, reached: bool, gap: float) -> None:
        cells = []
        c = end
        while c != -1:
            cells.append(c)
            c = came[c]
        cells.reverse()
        self.path = [self.map.pos(c) for c in cells]
        self.moves = [how.get(c, "walk") for c in cells]
        self.best_gap = gap
        self.runs += 1
        self.state = "done" if reached else ("partial" if len(self.path) > 1 else "failed")


# ====================================================================== loading per level
_loaded: dict[str, NavMap | None] = {}


def for_map(raw_map: str) -> NavMap | None:
    """The surveyed map of a level, if the mod has one (loaded once)."""
    if raw_map in _loaded:
        return _loaded[raw_map]
    path = os.path.join(MAP_DIR, f"{raw_map}.nav")
    m = None
    if os.path.exists(path):
        try:
            m = NavMap.load(path)
            from . import trace

            trace.note(f"surveyed map: loaded {raw_map}, {len(m)} points, {m.cell / 100:.0f} m grid")
        except Exception as e:  # noqa: BLE001
            from . import trace

            trace.note(f"surveyed map: couldn't load {path}: {type(e).__name__}: {e}")
    _loaded[raw_map] = m
    return m
