"""Running level surveys (navmap.Survey) inside the game, for any level.

Three ways:
* bla_survey          the level you're in, at full speed (the game runs slowly meanwhile), with
                      spoken progress every 10%;
* bla_survey all      every level of the game in one go: loads each one that has no map yet,
                      surveys it, saves it, moves on. For preparing a release;
* in the background   any level the mod has no map for is surveyed while you play, a few
                      milliseconds a frame, so even a level nobody has surveyed gets a map
                      ("Survey levels in the background", on by default).

Maps are saved to the mod's nav_maps folder, where they're used straight away (and from where
they're shipped with the mod).
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from . import game

FULL_SPEED = 0.06        # seconds of surveying per frame when asked for
BACKGROUND = 0.003       # and in the background
BACKGROUND_DELAY = 30.0  # seconds after entering a level before a background survey starts
SETTLE = 12.0            # seconds after a level loads (in "all" mode) before surveying it
SKIP_MAPS = {"menumap", "loader", "fakeentry_p", "testmap"}
MAX_ATTEMPTS = 2         # "all" mode: a level that fails (or crashes the game) this often is skipped
LOAD_TIMEOUT = 150.0     # seconds to wait for a level to load before trying another way / skipping
MIN_POINTS = 500         # a survey that found less floor than this is wrong (line tests failing): not saved
GAMEPLAY_CLASSES = ["NavigationPoint", "WillowInteractiveObject", "PopulationOpportunityPoint", "WillowTrigger",
                    "StationTeleporterExitPoint", "FastTravelStation", "LevelTravelStation", "WillowAIPawn"]


def _raw_map(pc: Any) -> str:
    try:
        return str(pc.WorldInfo.GetMapName(False))
    except Exception:
        return ""


def level_bounds(pc: Any) -> tuple | None:
    """The playable part of the level: where its navigation points, usable things, spawn points
    and characters are (the middle 98%, so stray far-off objects don't count), plus a margin."""
    pts = []
    for a in game.world_actors(GAMEPLAY_CLASSES):
        q = game.location(a)
        if q is not None and any(abs(c) > 1 for c in q):
            pts.append(q)
    me = game.location(game.player_pawn(pc)) if pc is not None else None
    if me is not None:
        pts.append(me)
    if len(pts) < 5:
        return None

    def span(i: int, lo_m: float, hi_m: float, keep: int) -> tuple[float, float]:
        v = sorted(p[i] for p in pts)
        n = len(v)
        cut = (100 - keep) // 2
        return v[max(0, n * cut // 100)] - lo_m, v[min(n - 1, n * (100 - cut) // 100)] + hi_m

    x0, x1 = span(0, 2500, 2500, 98)
    y0, y1 = span(1, 2500, 2500, 98)
    # Heights: the middle 90% only. The game parks some objects far below the map (Windshear
    # Waste has some 1.9 km down), and a range that deep makes every measurement slower.
    z0, z1 = span(2, 2500, 3500, 90)
    return (x0, y0, z0, x1, y1, z1)


def all_levels() -> list[str]:
    """Every level of the game (its *_P packages), in name order."""
    from .speech import MOD_DIR

    cooked = os.path.normpath(os.path.join(MOD_DIR, "..", "..", "WillowGame", "CookedPCConsole"))
    try:
        names = sorted(f[:-4] for f in os.listdir(cooked) if re.fullmatch(r"(?i)[a-z0-9_]+_p\.upk", f))
    except OSError:
        return []
    return [n for n in names if n.lower() not in SKIP_MAPS]


class Surveyor:
    def __init__(self) -> None:
        self.survey: Any = None
        self.map = ""
        self.mode = ""              # "now", "background", "all"
        self.budget = FULL_SPEED
        self.told = 0
        self.background = True
        self.queue: list[str] = []   # levels still to do in "all" mode
        self.arrived = 0.0          # when the current level was entered
        self.seen_map = ""
        self.failed: set[str] = set()
        self.started_at = 0.0
        self.world: Any = None      # the level itself, which line tests are run through

    # ---------------------------------------------------------------- "all" mode bookkeeping
    def _progress_file(self) -> str:
        from .trace import LOG_DIR

        return os.path.join(LOG_DIR, "survey_all.json")

    def _attempts(self) -> dict:
        try:
            with open(self._progress_file(), encoding="utf-8") as f:
                return json.load(f).get("attempts", {})
        except Exception:
            return {}

    def _count_attempt(self, raw: str) -> None:
        """Written before a level is loaded, so a level that crashes the game is known about
        when the run is started again."""
        att = self._attempts()
        att[raw] = att.get(raw, 0) + 1
        try:
            os.makedirs(os.path.dirname(self._progress_file()), exist_ok=True)
            with open(self._progress_file(), "w", encoding="utf-8") as f:
                json.dump({"attempts": att}, f, indent=1)
        except Exception:
            pass

    # ---------------------------------------------------------------- asking
    def request(self, what: str) -> str:
        from .navmap import MAP_DIR

        if what.strip().lower() == "all":
            att = self._attempts()
            todo = [m for m in all_levels() if not os.path.exists(os.path.join(MAP_DIR, f"{m}.nav"))]
            skipped = [m for m in todo if att.get(m, 0) >= MAX_ATTEMPTS]
            todo = [m for m in todo if m not in skipped]
            self.queue, self.mode, self.opened, self.tried_start = todo, "all", "", False
            self.cancel_survey()
            from . import trace

            trace.note(f"survey all: {len(todo)} levels to do: {', '.join(todo)}"
                       + (f"; skipped after {MAX_ATTEMPTS} failed tries: {', '.join(skipped)}" if skipped else ""))
            return f"Surveying all levels: {len(todo)} without a map. Each one loads in turn"
        pc = game.pc()
        if self._start(pc, "now"):
            return "Surveying this level. The game will run slowly until it's done"
        return "Can't survey here yet: the mod's line tests aren't working, or this isn't a level"

    def cancel_survey(self) -> None:
        self.survey, self.map = None, ""

    def _start(self, pc: Any, mode: str) -> bool:
        from .navmap import Survey

        raw = _raw_map(pc)
        pawn = game.player_pawn(pc) if pc is not None else None
        if not raw or raw.lower() in SKIP_MAPS or pawn is None or not game.FLOOR_SEEN:
            return False
        bounds = level_bounds(pc)
        if bounds is None:
            return False
        # Line tests run through the level itself (it doesn't die or respawn the way your
        # character does), fetched fresh each frame.
        self.world = pc.WorldInfo
        self.survey = Survey(lambda a, b: game.fast_trace(self.world, a, b), bounds)
        self.map, self.mode, self.told = raw, mode, 0
        self.budget = BACKGROUND if mode == "background" else FULL_SPEED
        self.started_at = time.perf_counter()
        m = self.survey.map
        from . import trace

        trace.note(f"survey: {raw} ({mode}): {m.nx} by {m.ny} m, heights {bounds[2]:.0f} to {bounds[5]:.0f}")
        return True

    def _console(self, pc: Any, command: str) -> None:
        for args in ((command, False), (command,)):
            try:
                pc.ConsoleCommand(*args)
                return
            except Exception:
                continue

    # ---------------------------------------------------------------- every frame
    def tick(self) -> None:
        from .navmap import MAP_DIR, for_map
        from .speech import speech

        pc = game.pc()
        if pc is None:
            return
        raw = _raw_map(pc)
        now = time.perf_counter()
        if raw != self.seen_map:
            self.seen_map, self.arrived = raw, now
            if self.survey is not None and raw != self.map:
                from . import trace

                trace.note(f"survey: left {self.map} before it was finished; dropped")
                self.cancel_survey()
        # "all" mode: load the next level that needs a map
        if self.mode == "all" and self.survey is None:
            while self.queue and os.path.exists(os.path.join(MAP_DIR, f"{self.queue[0]}.nav")):
                self.queue.pop(0)
            if not self.queue:
                self.mode = ""
                speech.say("All levels surveyed", interrupt=False)
            elif raw.lower() != self.queue[0].lower():
                nxt = self.queue[0]
                if now - self.arrived > 5.0 and getattr(self, "opened", "") != nxt:
                    from . import trace

                    self.opened, self.tried_start, self.open_at = nxt, False, now
                    self._count_attempt(nxt)
                    trace.note(f"survey all: loading {nxt} ({len(self.queue)} to go)")
                    self._console(pc, f"open {nxt}")
                elif (getattr(self, "opened", "") == nxt and not self.tried_start
                        and now - getattr(self, "open_at", now) > LOAD_TIMEOUT / 2):
                    self.tried_start = True              # "open" didn't load it: UE3's other way
                    self._console(pc, f"start {nxt}")
                elif getattr(self, "opened", "") == nxt and now - getattr(self, "open_at", now) > LOAD_TIMEOUT:
                    from . import trace

                    trace.note(f"survey all: couldn't load {nxt}; skipped")
                    self.queue.pop(0)
                    self.arrived = now
            elif now - self.arrived > SETTLE:
                if not self._start(pc, "all"):
                    self.arrived = now      # line tests not ready yet: try again shortly
        # the background: any level with no map
        if (self.survey is None and self.mode != "all" and self.background and raw
                and raw.lower() not in SKIP_MAPS and raw not in self.failed
                and now - self.arrived > BACKGROUND_DELAY and for_map(raw) is None):
            if not self._start(pc, "background"):
                self.arrived = now
        if self.survey is None:
            return
        try:
            self.world = pc.WorldInfo
        except Exception:
            return
        try:
            state = self.survey.step(self.budget)
        except Exception as e:  # noqa: BLE001
            from . import trace

            trace.note(f"survey: {self.map} failed: {type(e).__name__}: {e}")
            if self.mode == "all":
                self.arrived = now                    # try this level again shortly
                if self._attempts().get(self.map, 0) >= MAX_ATTEMPTS and self.queue and self.queue[0] == self.map:
                    trace.note(f"survey all: {self.map} failed {MAX_ATTEMPTS} times; skipped")
                    self.queue.pop(0)
                elif self.queue and self.queue[0] == self.map:
                    self._count_attempt(self.map)
            else:
                self.failed.add(self.map)
            self.cancel_survey()
            return
        pct = int(self.survey.progress() * 10)
        if self.mode == "now" and pct > self.told and state != "done":
            self.told = pct
            speech.say(f"Survey {pct * 10} percent", interrupt=False)
        if state == "done":
            self._save()

    def _save(self) -> None:
        from . import navmap, trace
        from .speech import speech

        s, raw = self.survey, self.map
        path = os.path.join(navmap.MAP_DIR, f"{raw}.nav")
        took = time.perf_counter() - self.started_at
        if len(s.map) < MIN_POINTS:
            trace.note(f"survey: {raw} found only {len(s.map)} points of floor; something went wrong, not saved")
            self.failed.add(raw)
            if self.mode == "all" and self.queue and self.queue[0] == raw:
                self.queue.pop(0)
            self.cancel_survey()
            if self.mode != "all":
                self.mode = ""
            return
        s.map.save(path, {"map": raw, "traces": s.traces, "seconds": round(took),
                          "time": time.strftime("%Y-%m-%d %H:%M:%S")})
        navmap._loaded.pop(raw, None)            # use it straight away
        trace.note(f"survey: {raw} done: {len(s.map)} points, {s.traces} line tests, {took:.0f} s, "
                   f"{os.path.getsize(path) // 1024} KB, saved to {path}")
        if self.mode == "now":
            speech.say("Survey finished. Routes here now use it", interrupt=False)
        self.cancel_survey()
        if self.mode != "all":
            self.mode = ""


surveyor = Surveyor()


def _cmd(line: str, cmd_len: int) -> None:
    from .speech import speech

    msg = surveyor.request(line[cmd_len:])
    print(f"[Borderlands Access] {msg}")
    speech.say(msg)


def register_command() -> None:
    try:
        from unrealsdk import commands

        if not commands.has_command("bla_survey"):
            commands.add_command("bla_survey", _cmd)
    except Exception:
        pass


def unregister_command() -> None:
    try:
        from unrealsdk import commands

        commands.remove_command("bla_survey")
    except Exception:
        pass
