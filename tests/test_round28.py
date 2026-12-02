"""Tests for: surveyed level maps (navmap, surveyor)."""
import enum, sys, time, types
from types import SimpleNamespace as NS

sys.path.insert(0, sys.argv[1])

class EInputEvent(enum.IntEnum):
    IE_Pressed = 0; IE_Released = 1

class _Opt:
    __hash__ = None   # like the real mod manager's options (dataclasses): can't be dict keys
    def __init__(self, ident, value=None, *a, description="", display_name=None, **k):
        self.identifier = ident; self.display_name = display_name or ident; self.description = description
        self.value = value; self.default_value = value; self.is_hidden = False
class BoolOption(_Opt): pass
class SliderOption(_Opt):
    def __init__(self, ident, value, min_value=0, max_value=100, step=1, is_integer=True, **k):
        super().__init__(ident, value, **k); self.min_value = min_value; self.max_value = max_value
        self.step = step; self.is_integer = is_integer
class DropdownOption(_Opt):
    def __init__(self, ident, value, choices=(), **k):
        super().__init__(ident, value, **k); self.choices = list(choices)
class ButtonOption(_Opt):
    def __init__(self, ident, on_press=None, **k):
        super().__init__(ident, None, **k); self.on_press = on_press
mb = types.ModuleType("mods_base")
for c in (BoolOption, DropdownOption, SliderOption, ButtonOption):
    setattr(mb, c.__name__, c)
mb.GroupedOption = lambda ident, children, **k: NS(children=children, display_name=ident, identifier=ident, is_hidden=False)
mb.EInputEvent = EInputEvent
mb.keybind = lambda ident, key=None, callback=None, **k: NS(identifier=ident, key=key, callback=callback)
saves = []
mb.build_mod = lambda **k: NS(save_settings=lambda: saves.append(1), settings_file=None)
world = NS(pc=None)
mb.get_pc = lambda: world.pc
sys.modules["mods_base"] = mb

objects = {}  # class name -> list of objects for find_all
us = types.ModuleType("unrealsdk")
us.make_struct = lambda name, **f: NS(**f)
us.find_all = lambda cls, exact=True: list(objects.get(cls, []))
FAKE = {}  # class name -> [(function, [(param, param class)])]
def _chain(items):
    first = None
    for it in reversed(items):
        it.Next = first; first = it
    return first
def find_class(name):
    owner = NS(Name=name, Outer=NS(Name="WillowGame"))
    funcs = []
    for fn, params in FAKE.get(name, []):
        ps = [NS(Class=NS(Name="ObjectProperty"), Name=p, PropertyFlags=0x80, PropertyClass=NS(Name=c)) for p, c in params]
        funcs.append(NS(Class=NS(Name="Function"), Name=fn, Children=_chain(ps)))
    owner.Children = _chain(funcs)
    return NS(_find=lambda fn: NS(Outer=owner), _superfields=lambda: [owner])
us.find_class = find_class
hooked = {}
hk = types.ModuleType("unrealsdk.hooks")
class Type(enum.Enum): PRE = 0; POST = 1
hk.Type = Type; hk.Block = object()
hk.add_hook = lambda name, kind, ident, cb: hooked.__setitem__((name, kind), cb)
hk.remove_hook = lambda name, kind, ident: hooked.pop((name, kind), None)
us.hooks = hk
cmds = types.ModuleType("unrealsdk.commands")
cmds.has_command = lambda n: False; cmds.add_command = lambda n, cb: True; cmds.remove_command = lambda n: True
us.commands = cmds
sys.modules.update({"unrealsdk": us, "unrealsdk.hooks": hk, "unrealsdk.commands": cmds})

FAKE["StatusMenuExGFxMovie"] = [("HandleInputKey", []), ("HandleMapInputKey", []), ("HandleSkillsInputKey", []),
                                 ("HandleInventoryInputKey", []), ("HandleKeyDefaults", [])]
FAKE["InventoryCardGFx"] = [("SetItemCardEx", [("WPC", "WillowPlayerController"), ("InventoryItem", "WillowInventory"),
                                                ("ComparisonItem", "WillowInventory")]),
                             ("SetFocusItem", [("Item", "WillowInventory")]),
                             ("SetDef", [("Def", "WillowInventoryDefinition")])]
FAKE["StatusMenuInventoryPanelGFxObject"] = [("OnHighlight", [("Thing", "WillowInventory")])]
import bl2_access as m
from bl2_access.menu_reader import reader
from bl2_access import features as F
said = []
m.speaker.say = lambda t, interrupt=True: said.append((t, interrupt))
played = []
m.audio_engine.play = lambda group, data: played.append(group)
m.on_enable()

def call(cls, fn, obj, kind=Type.PRE, **args):
    a = NS(**args); props = [NS(Name=k) for k in args]
    a._type = NS(_properties=lambda: props)
    hooked[(f"WillowGame.{cls}:{fn}", kind)](obj, a, None, None)

# ================================================================ round 28: surveyed level maps
import math, os, tempfile, shutil
from bl2_access import trace as T
from bl2_access import navmap as NM
from bl2_access import navigation as NAV
notes = []
T.note = lambda text: notes.append(text)

# A small level: ground at 0 (solid below); a platform 3 m up (x 1200..1600, y 200..800) reached by a
# ramp along its south side (y 0..200 rising from x 600 to 1200); a 1 m crate (x 400..600, y 1000..1200);
# a bridge deck at 3 m (x 0..300, y 400..600, 20 thick) over the road.
def floor_top(x, y):
    if 1200 <= x <= 1600 and 200 <= y <= 800: return 300.0
    if 600 <= x < 1200 and 0 <= y < 200: return 300.0 * (x - 600) / 600
    if 1200 <= x <= 1600 and 0 <= y < 200: return 300.0
    if 400 <= x <= 600 and 1000 <= y <= 1200: return 100.0
    return 0.0
def solid(x, y, z):
    if z <= floor_top(x, y): return True
    if 0 <= x <= 300 and 400 <= y <= 600 and 280 <= z <= 300: return True    # the bridge deck
    return False
def trace(a, b):
    n = max(2, int(math.dist(a, b) / 12))
    return not any(solid(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, a[2] + (b[2] - a[2]) * i / n)
                   for i in range(n + 1))

sv = NM.Survey(trace, (0.0, 0.0, -500.0, 1800.0, 1400.0, 1500.0))
while sv.step(1.0) != "done":
    pass
mp = sv.map
print(f"survey: {len(mp)} points, {mp.nx}x{mp.ny} columns, {sv.traces} line tests")
def col(x, y): return [mp.z[i] for i in mp.column(*mp.cell_of(x, y))]
def near(got, want): return len(got) == len(want) and all(abs(g - w) <= 15 for g, w in zip(got, want))
assert near(col(100, 500), [0, 300]), col(100, 500)          # under the bridge and on it
assert near(col(1400, 500), [300]), col(1400, 500)
assert near(col(500, 1100), [100]), col(500, 1100)
assert abs(col(900, 100)[0] - 150) < 20, col(900, 100)                       # half way up the ramp
def link(a, b):
    i = next(iter(mp.column(*mp.cell_of(*a)))); j = mp.cell_of(*b)
    for k, kind in mp.moves_from(i):
        if (mp.cx[k], mp.cy[k]) == j: return kind
    return 0
assert link((300, 1100), (400, 1100)) == NM.JUMP, link((300, 1100), (400, 1100))     # onto the crate
assert link((400, 1100), (300, 1100)) == NM.WALK or link((400, 1100), (300, 1100)) == NM.DROP
assert link((1100, 500), (1200, 500)) == 0                                   # can't climb the 3 m wall
assert link((1200, 500), (1100, 500)) == NM.DROP                             # but can drop off it
assert link((800, 100), (900, 100)) == NM.WALK and link((900, 100), (800, 100)) == NM.WALK   # the ramp
print("survey OK")

# --- saved and loaded back exactly
d = tempfile.mkdtemp()
p = os.path.join(d, "Test_P.nav")
mp.save(p, {"map": "Test_P"})
m2 = NM.NavMap.load(p)
assert list(m2.z) == list(mp.z) and list(m2.links) == list(mp.links) and m2.nx == mp.nx and m2.meta["map"] == "Test_P"
print(f"saved and loaded OK ({os.path.getsize(p)} bytes)")

# --- routes over the map: up the ramp to the platform, onto the crate with a jump, along under the bridge
def plan(start, goal):
    pl = NM.MapPlanner(m2); pl.start(start, goal)
    while pl.step(seconds=1.0) == "running":
        pass
    return pl
pl = plan((1000.0, 500.0, 0.0), (1400.0, 500.0, 400.0))
print("to the platform:", pl.state, len(pl.path), "points, lowest y", round(min(q[1] for q in pl.path)))
assert pl.state == "done" and min(q[1] for q in pl.path) < 200 and "jump" not in pl.moves     # by the ramp
pl = plan((200.0, 1100.0, 0.0), (500.0, 1100.0, 300.0))   # a marker over the crate: only its top counts
assert pl.state == "done" and "jump" in pl.moves, pl.moves
pl = plan((1400.0, 500.0, 300.0), (1000.0, 500.0, 0.0))
assert pl.state == "done" and "drop" in pl.moves, pl.moves                    # the quick way down
pl = plan((100.0, 300.0, 0.0), (100.0, 1300.0, 0.0))
assert pl.state == "done" and all(q[2] < 50 for q in pl.path)                 # under the bridge, not over it
print("routes OK")

# --- the beacon uses a surveyed map when the level has one, even without working line tests
NM.MAP_DIR = d; NM._loaded.clear()
G_ = NAV.game
saved = (G_.FLOOR_SEEN, G_.location, G_.feet_z)
G_.FLOOR_SEEN = False
G_.location = lambda a: (a.Location.X, a.Location.Y, a.Location.Z)
G_.feet_z = lambda a: a.Location.Z - 90
class Pw:
    def __init__(s, x, y, z):
        s.Location = NS(X=x, Y=y, Z=z); s.Velocity = NS(X=0.0, Y=0.0, Z=0.0); s.Acceleration = NS(X=0.0, Y=0.0, Z=0.0)
        s.CylinderComponent = NS(CollisionHeight=90); s.BaseEyeHeight = 60; s.Controller = None
pcx = NS(WorldInfo=NS(GetMapName=lambda b: "Test_P"))
r = NAV.Route(); me = Pw(1000.0, 500.0, 90.0); notes.clear()
pt = None
for k in range(200):
    pt = r.next_point(pcx, (me.Location.X, me.Location.Y, 150.0), (1400.0, 500.0, 360.0), None, "Platform", k * 0.1, me)
    if r.path_kind == "done":
        break
print("beacon heads for", tuple(round(c) for c in pt), "kind", r.path_kind)
assert r.path_kind == "done" and isinstance(r.planner, NM.MapPlanner)
assert pt[1] < 300 and pt[0] < 1250, pt                                       # toward the ramp, not the wall
assert any("surveyed map: loaded Test_P" in n for n in notes)
G_.FLOOR_SEEN, G_.location, G_.feet_z = saved
print("beacon on a surveyed map OK")

# --- the surveyor: this level at full speed, saved where it's used straight away
import bl2_access.surveyor as SV
from bl2_access.surveyor import surveyor
T.LOG_DIR = tempfile.mkdtemp()            # the all-levels bookkeeping goes here, not the real logs
SV.MIN_POINTS = 50                        # the test level is small
class Act:
    def __init__(s, x, y, z): s.Location = NS(X=x, Y=y, Z=z)
acts = [Act(x, y, 0.0) for x, y in ((0, 0), (1800, 1400), (900, 700), (300, 1100), (1400, 500), (100, 100))]
saved2 = (G_.world_actors, G_.player_pawn, G_.fast_trace, G_.FLOOR_SEEN, G_.location, G_.pc)
G_.world_actors = lambda classes: acts
G_.location = lambda a: (a.Location.X, a.Location.Y, a.Location.Z)
G_.player_pawn = lambda pc=None: me
G_.fast_trace = lambda pawn, a, b: trace(a, b)
G_.FLOOR_SEEN = True
pc2 = NS(WorldInfo=NS(GetMapName=lambda b: "Small_P"), opened=[])
pc2.ConsoleCommand = lambda c, w=False: pc2.opened.append(c)
G_.pc = lambda: pc2
b = SV.level_bounds(pc2)
assert b[0] < -2000 and b[3] > 4000 and b[2] < -1500, b
SV.level_bounds = lambda pc: (0.0, 0.0, -500.0, 1800.0, 1400.0, 1500.0)   # keep the test quick
said.clear()
SV._cmd("bla_survey", 10)
assert surveyor.survey is not None and said[-1][0].startswith("Surveying this level"), said
surveyor.budget = 5.0
for _ in range(50):
    surveyor.tick()
    if surveyor.survey is None:
        break
assert os.path.exists(os.path.join(d, "Small_P.nav")), os.listdir(d)
assert said[-1][0] == "Survey finished. Routes here now use it", said[-3:]
assert NM.for_map("Small_P") is not None
print("survey command OK")

# --- the background: a level with no map is surveyed while you play, quietly
said.clear()
pc2.WorldInfo.GetMapName = lambda b: "Other_P"
clock = [1000.0]
SV.time = NS(perf_counter=lambda: clock[0], strftime=__import__("time").strftime)
surveyor.tick(); assert surveyor.survey is None                       # not straight away
notes.clear()
clock[0] += SV.BACKGROUND_DELAY + 1
for _ in range(400):
    surveyor.tick()
    if surveyor.survey is None and os.path.exists(os.path.join(d, "Other_P.nav")):
        break
assert any(n.startswith("survey: Other_P (background)") for n in notes), notes
assert os.path.exists(os.path.join(d, "Other_P.nav")) and not said, said
print("background survey OK")

# --- every level: each one without a map is loaded in turn
SV.all_levels = lambda: ["Ice_P", "Small_P"]
said.clear()
SV._cmd("bla_survey all", 10)
assert said[-1][0].startswith("Surveying all levels: 1 without a map"), said
clock[0] += 10; surveyor.tick()
assert pc2.opened == ["open Ice_P"], pc2.opened
pc2.WorldInfo.GetMapName = lambda b: "Ice_P"
surveyor.tick(); clock[0] += SV.SETTLE + 1; surveyor.tick()
assert surveyor.survey is not None and surveyor.mode == "all"
surveyor.budget = 5.0
for _ in range(60):
    surveyor.tick()
    if surveyor.mode == "":
        break
assert os.path.exists(os.path.join(d, "Ice_P.nav")) and said[-1][0] == "All levels surveyed", said[-2:]
print("all levels OK")

# --- unattended safety: line tests that stop answering (a level change, a loading screen) stop the
# survey instead of being taken for open space, and nothing is saved; in "all" mode the level is retried
# and skipped after two failures; a level that failed to load is remembered across runs
import json as _json
answers = [0]
def flaky(pawn, a, b):
    answers[0] += 1
    return None if answers[0] > 300 else trace(a, b)
G_.fast_trace = flaky
pc2.WorldInfo.GetMapName = lambda b: "Broken_P"
SV.all_levels = lambda: ["Broken_P"]
notes.clear(); said.clear()
SV._cmd("bla_survey all", 10)
clock[0] += SV.SETTLE + 1
for _ in range(400):
    clock[0] += 0.5
    surveyor.tick()
    if surveyor.mode == "":
        break
print("flaky:", [n for n in notes if "Broken_P" in n][:6])
assert not os.path.exists(os.path.join(d, "Broken_P.nav"))
assert any("survey: Broken_P failed" in n and "stopped answering" in n for n in notes), notes
assert any("Broken_P failed 2 times; skipped" in n for n in notes), notes
att = _json.load(open(os.path.join(T.LOG_DIR, "survey_all.json")))["attempts"]
assert att.get("Broken_P", 0) >= 2, att
SV._cmd("bla_survey all", 10)
assert any("skipped after 2 failed tries: Broken_P" in n for n in notes), notes
surveyor.mode = ""; surveyor.queue = []
G_.fast_trace = lambda pawn, a, b: trace(a, b)
print("unattended safety OK")

G_.world_actors, G_.player_pawn, G_.fast_trace, G_.FLOOR_SEEN, G_.location, G_.pc = saved2
shutil.rmtree(d, ignore_errors=True)
m.on_disable()
print("ALL ROUND 28 TESTS OK")
