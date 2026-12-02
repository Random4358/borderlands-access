"""Recording a level's mission logic and contents, from inside the game.

The first time you enter a level (a few seconds after it loads), the mod writes
logs/levels/<map>.jsonl, one JSON record per line, spread over frames so the game doesn't stall:

* "seq": every object of the level's script (Kismet): events ("when this is used"), actions
  ("advance the mission to this stage"), conditions, variables, with their designers' comments
  and their links (which action each event leads to, which object each variable holds). This is
  where an objective's real completion lives: "Advance to FindGearSet" is one of these.
* "link": objects that tie level things to missions (LinkedMission / LinkedObjective).
* "actor": everything placed in the level: class, name, position; for usable things, doors,
  triggers, pickups, waypoints, travel stations, lifts and characters, their properties too.

Once per game session it also writes logs/levels/_missions.jsonl: every mission, objective set
(stage) and objective definition, with their texts and links.

Values are written generically (the layouts of these objects aren't documented): numbers and
text as they are, objects as {"$ref": "<short path>"}, structs as dictionaries, arrays as lists.
Empty values are left out. Console command: bla_level re-records the level you're in.
"""

from __future__ import annotations

import enum
import json
import os
import re
import time
from typing import Any, Iterator

from . import game

VERSION = 1
WAIT_AFTER_LOAD = 8.0     # seconds after a new map before recording (let streaming finish)
BUDGET = 0.006            # seconds of work per frame
SEQ_DEPTH = 5             # how deep to follow structs/arrays inside script objects (their links)
ACTOR_DEPTH = 2
INTERESTING = re.compile(r"(?i)interactive|trigger|door|pickup|waypoint|travel|station|vending|interp|ladder|"
                         r"jump|elevator|lift|pawn|spawner|mission|button|switch|teleport|objective|bank|stash")
SKIP_PROPS = {"ObjPosX", "ObjPosY", "DrawWidth", "DrawHeight", "ObjColor", "MaxWidth", "OutputLabelX",
              "InputLabelX", "VariableLabelY", "bDeleteMe", "Components", "AllComponents", "Children",
              "Next", "Outer", "Class", "ObjectArchetype", "VfTable_IIMission", "VfTable_IIMissionObjective",
              "WorldInfo", "Base", "Owner", "Instigator", "Touching", "Attached", "CollisionComponent",
              "Mesh", "StaticMeshComponent", "LightEnvironment", "SkeletalMeshComponent", "LastRenderTime",
              "CreationTime", "LastSlowRenderTime"}


def short(path: str) -> str:
    """'Glacial_P.TheWorld:PersistentLevel.Main_Sequence.SeqAct_3' -> 'Glacial_P:Main_Sequence.SeqAct_3'."""
    m = re.match(r"([^.:]+)\.TheWorld:PersistentLevel\.(.+)", path)
    return f"{m.group(1)}:{m.group(2)}" if m else path


def _path(o: Any) -> str:
    try:
        return short(str(o._path_name()))
    except Exception:
        return str(getattr(o, "Name", "?"))


def _empty(v: Any) -> bool:
    return v is None or v is False or v == 0 or v == "" or v == [] or v == {} or v == "None"


def ser(v: Any, depth: int) -> Any:
    """A JSON-able copy of a value read from the game."""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, enum.Enum):
        return str(v.name)
    if hasattr(v, "Class") and hasattr(v, "_path_name"):
        return {"$ref": _path(v)}   # a game object: by reference
    fields = None
    try:
        fields = list(v._type._properties())
    except Exception:
        fields = None
    if fields is not None:          # a struct
        if depth <= 0:
            return "{...}"
        out = {}
        for p in fields:
            n = str(p.Name)
            if n in SKIP_PROPS:
                continue
            try:
                s = ser(getattr(v, n), depth - 1)
            except Exception:
                continue
            if not _empty(s):
                out[n] = s
        return out
    try:
        items = list(v)
    except Exception:
        return str(v)[:200]
    if depth <= 0:
        return f"[{len(items)} items]"
    return [ser(x, depth - 1) for x in items[:256]]


def props(o: Any, depth: int) -> dict:
    out = {}
    try:
        plist = list(o.Class._properties())
    except Exception:
        return out
    for p in plist:
        n = str(p.Name)
        if n in SKIP_PROPS:
            continue
        try:
            s = ser(getattr(o, n), depth)
        except Exception:
            continue
        if not _empty(s):
            out[n] = s
    return out


def _in_world(o: Any) -> bool:
    try:
        p = str(o._path_name())
    except Exception:
        return False
    return ".TheWorld:" in p and "Default__" not in p


def _all(cls: str) -> list:
    try:
        import unrealsdk

        return list(unrealsdk.find_all(cls, exact=False))
    except Exception:
        return []


class LevelMap:
    def __init__(self) -> None:
        self.map = ""
        self.map_since = 0.0
        self.job: Iterator[None] | None = None
        self.recorded: set[str] = set()
        self.missions_done = False
        self.forced = False
        self.enabled = True

    def out_dir(self) -> str:
        from .trace import LOG_DIR

        return os.path.join(LOG_DIR, "levels")

    def tick(self) -> None:
        if not self.enabled and not self.forced:
            return
        pc = game.pc()
        if pc is None:
            return
        try:
            raw = str(pc.WorldInfo.GetMapName(False))
        except Exception:
            return
        now = time.perf_counter()
        if raw != self.map:
            self.map, self.map_since, self.job = raw, now, None
        if self.job is None and raw and raw.lower() not in ("menumap", "loader"):
            due = now - self.map_since >= WAIT_AFTER_LOAD
            if due and (self.forced or (raw not in self.recorded and not self._exists(raw))):
                self.forced = False
                self.recorded.add(raw)
                self.job = self._record(raw)
        if self.job is not None:
            end = time.perf_counter() + BUDGET
            try:
                while time.perf_counter() < end:
                    next(self.job)
            except StopIteration:
                self.job = None
            except Exception as e:  # noqa: BLE001
                self.job = None
                from . import trace

                trace.note(f"level data: recording {raw} failed: {type(e).__name__}: {e}")

    def _exists(self, raw: str) -> bool:
        path = os.path.join(self.out_dir(), f"{raw}.jsonl")
        try:
            with open(path, encoding="utf-8") as f:
                head = json.loads(f.readline())
            return head.get("version") == VERSION
        except Exception:
            return False

    def _record(self, raw: str) -> Iterator[None]:
        from . import trace

        t0 = time.perf_counter()
        os.makedirs(self.out_dir(), exist_ok=True)
        lines = [json.dumps({"kind": "header", "map": raw, "version": VERSION,
                             "time": time.strftime("%Y-%m-%d %H:%M:%S")})]
        counts = {"seq": 0, "link": 0, "actor": 0}
        yield
        # the level's script: every sequence object, with its links
        for o in _all("SequenceObject"):
            if not _in_world(o):
                continue
            lines.append(json.dumps({"kind": "seq", "class": game.class_name(o), "name": _path(o),
                                     "props": props(o, SEQ_DEPTH)}, default=str))
            counts["seq"] += 1
            yield
        # objects tying level things to missions
        from .quests import LINK_CLASSES

        for cls in LINK_CLASSES:
            for o in _all(cls):
                if "Default__" in _path(o):
                    continue
                lines.append(json.dumps({"kind": "link", "class": game.class_name(o), "name": _path(o),
                                         "props": props(o, 3)}, default=str))
                counts["link"] += 1
                yield
        # everything placed
        for o in _all("Actor"):
            if not _in_world(o):
                continue
            cls = game.class_name(o)
            rec: dict = {"kind": "actor", "class": cls, "name": _path(o)}
            loc = game.location(o)
            if loc is not None:
                rec["loc"] = [round(c) for c in loc]
            if INTERESTING.search(cls):
                try:
                    rec["display"] = game.display_name(o)
                except Exception:
                    pass
                rec["props"] = props(o, ACTOR_DEPTH)
            lines.append(json.dumps(rec, default=str))
            counts["actor"] += 1
            yield
        path = os.path.join(self.out_dir(), f"{raw}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        trace.note(f"level data: recorded {raw}: {counts['seq']} script objects, {counts['link']} mission links, "
                   f"{counts['actor']} placed things, in {time.perf_counter() - t0:.1f} s, to {path}")
        if not self.missions_done:
            self.missions_done = True
            yield from self._record_missions()

    def _record_missions(self) -> Iterator[None]:
        from . import trace

        lines = [json.dumps({"kind": "header", "version": VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S")})]
        n = 0
        for cls, kind in (("MissionDefinition", "mission"), ("MissionObjectiveSetDefinition", "stage"),
                          ("MissionObjectiveDefinition", "objective")):
            for o in _all(cls):
                if "Default__" in _path(o):
                    continue
                lines.append(json.dumps({"kind": kind, "class": game.class_name(o), "name": _path(o),
                                         "props": props(o, 3)}, default=str))
                n += 1
                yield
        path = os.path.join(self.out_dir(), "_missions.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        trace.note(f"level data: recorded {n} missions, stages and objectives to {path}")

    def force(self) -> None:
        """Record the level you're in again (console: bla_level)."""
        self.forced = True
        self.job = None
        self.map_since = time.perf_counter() - WAIT_AFTER_LOAD


levelmap = LevelMap()


def _cmd(line: str, cmd_len: int) -> None:
    levelmap.force()
    print("[Borderlands Access] recording this level's data; see logs/levels")


def register_command() -> None:
    try:
        from unrealsdk import commands

        if not commands.has_command("bla_level"):
            commands.add_command("bla_level", _cmd)
    except Exception:
        pass


def unregister_command() -> None:
    try:
        from unrealsdk import commands

        commands.remove_command("bla_level")
    except Exception:
        pass
