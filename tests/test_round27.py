"""Tests for: recording level data (mission logic and contents)."""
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

# ================================================================ round 27: level data
import json, os, shutil, tempfile
from bl2_access import trace as T
from bl2_access import levelmap as LM
from bl2_access.levelmap import levelmap as lm, ser, short
notes = []
T.note = lambda text: notes.append(text)
T.LOG_DIR = tempfile.mkdtemp()

def struct(**f):
    s = NS(**f); s._type = NS(_properties=lambda: [NS(Name=k) for k in f]); return s
def uobj(cls, path, **f):
    o = NS(Name=path.rsplit(".", 1)[-1], **f)
    plist = [NS(Name=k) for k in f]
    o.Class = NS(Name=cls, _properties=lambda: plist)
    o._path_name = lambda: path
    return o

assert short("Glacial_Dynamic.TheWorld:PersistentLevel.Main_Sequence.SeqAct_3") == "Glacial_Dynamic:Main_Sequence.SeqAct_3"
import enum as _e
class Phys(_e.Enum): PHYS_Walking = 1
assert ser(Phys.PHYS_Walking, 2) == "PHYS_Walking" and ser(1.23456, 1) == 1.23

W_ = "Glacial_Dynamic.TheWorld:PersistentLevel."
stash = uobj("WillowInteractiveObject", W_ + "WillowInteractiveObject_258", Location=NS(X=100.0, Y=200.0, Z=30.0),
             InteractiveObjectDefinition=uobj("InteractiveObjectDefinition", "GD_Stash.ClaptrapsSecretStash_Igloo"))
advance = uobj("WillowSeqAct_MissionCustomEvent", W_ + "Main_Sequence.WillowSeqAct_X_4", ObjComment="Advance to FindGearSet",
               OutputLinks=[])
used = uobj("SequenceEventEnableByMission", W_ + "Main_Sequence.SeqEvent_Used_7", ObjComment="", Originator=stash,
            ObjPosX=100, OutputLinks=[struct(LinkDesc="Enabled_Used", Links=[struct(LinkedOp=advance, InputLinkIdx=0)])])
template = uobj("SequenceEventEnableByMission", "WillowGame.Default__SequenceEventEnableByMission", ObjComment="x")
link = uobj("BehaviorSequenceEnableByMission", W_ + "WillowInteractiveObject_258.BehaviorSequenceEnableByMission_0",
            LinkedMission=uobj("MissionDefinition", "GD_Episode02.M_Ep2_Blindsided"), bCreateWaypoint=True)
crate = uobj("StaticMeshActor", W_ + "StaticMeshActor_9", Location=NS(X=5.0, Y=6.0, Z=7.0), Secret="not recorded")
objects.update({"SequenceObject": [used, advance, template], "BehaviorSequenceEnableByMission": [link],
                "Actor": [stash, crate],
                "MissionDefinition": [uobj("MissionDefinition", "GD_Episode02.M_Ep2_Blindsided", MissionName="Blindsided")],
                "MissionObjectiveSetDefinition": [], "MissionObjectiveDefinition": []})
clock = [100.0]
LM.time = NS(perf_counter=lambda: clock[0], strftime=time.strftime)
LM.game.location = lambda a: (a.Location.X, a.Location.Y, a.Location.Z) if hasattr(a, "Location") else None
mapname = ["Glacial_P"]
world.pc = NS(WorldInfo=NS(GetMapName=lambda b: mapname[0]))
lm.enabled = True
def run(seconds):
    for _ in range(int(seconds * 10)):
        clock[0] += 0.1; lm.tick()
run(5); assert lm.job is None and not os.path.exists(os.path.join(T.LOG_DIR, "levels", "Glacial_P.jsonl"))  # waits for loading
run(10)
path = os.path.join(T.LOG_DIR, "levels", "Glacial_P.jsonl")
recs = [json.loads(l) for l in open(path, encoding="utf-8")]
print("records:", [(r["kind"], r.get("name")) for r in recs])
assert recs[0]["kind"] == "header" and recs[0]["map"] == "Glacial_P" and recs[0]["version"] == LM.VERSION
seq = {r["name"]: r for r in recs if r["kind"] == "seq"}
assert set(seq) == {"Glacial_Dynamic:Main_Sequence.SeqEvent_Used_7", "Glacial_Dynamic:Main_Sequence.WillowSeqAct_X_4"}
ev = seq["Glacial_Dynamic:Main_Sequence.SeqEvent_Used_7"]["props"]
assert ev["Originator"] == {"$ref": "Glacial_Dynamic:WillowInteractiveObject_258"}
assert ev["OutputLinks"][0] == {"LinkDesc": "Enabled_Used", "Links": [{"LinkedOp": {"$ref": "Glacial_Dynamic:Main_Sequence.WillowSeqAct_X_4"}}]}
assert "ObjPosX" not in ev and "ObjComment" not in ev            # editor layout and empty text left out
assert seq["Glacial_Dynamic:Main_Sequence.WillowSeqAct_X_4"]["props"]["ObjComment"] == "Advance to FindGearSet"
ln = [r for r in recs if r["kind"] == "link"]
assert ln and ln[0]["props"]["LinkedMission"] == {"$ref": "GD_Episode02.M_Ep2_Blindsided"}
acts = {r["name"]: r for r in recs if r["kind"] == "actor"}
assert acts["Glacial_Dynamic:WillowInteractiveObject_258"]["loc"] == [100, 200, 30]
assert acts["Glacial_Dynamic:WillowInteractiveObject_258"]["props"]["InteractiveObjectDefinition"] == {"$ref": "GD_Stash.ClaptrapsSecretStash_Igloo"}
assert "props" not in acts["Glacial_Dynamic:StaticMeshActor_9"]  # scenery: position only
assert any(n.startswith("level data: recorded Glacial_P: 2 script objects, 1 mission links, 2 placed things") for n in notes), notes
missions = [json.loads(l) for l in open(os.path.join(T.LOG_DIR, "levels", "_missions.jsonl"), encoding="utf-8")]
assert missions[1]["kind"] == "mission" and missions[1]["props"]["MissionName"] == "Blindsided"
print("level recorded OK")
# not again for the same level (also after a restart: the file is there)
notes.clear(); mapname[0] = "Loader"; run(10); mapname[0] = "Glacial_P"; run(10)
assert not any("recorded Glacial_P" in n for n in notes)
lm.recorded.clear(); mapname[0] = "Loader"; run(1); mapname[0] = "Glacial_P"; run(10)
assert not any("recorded Glacial_P" in n for n in notes)
# bla_level records it again
LM._cmd("bla_level", 9); run(1)
assert any("recorded Glacial_P" in n for n in notes)
# the setting off: nothing recorded for a new level
lm.enabled = False; notes.clear(); mapname[0] = "Ice_P"; run(15)
assert not os.path.exists(os.path.join(T.LOG_DIR, "levels", "Ice_P.jsonl"))
lm.enabled = True; run(15)
assert os.path.exists(os.path.join(T.LOG_DIR, "levels", "Ice_P.jsonl"))
print("once per level OK")
shutil.rmtree(T.LOG_DIR, ignore_errors=True)
m.on_disable()
print("ALL ROUND 27 TESTS OK")
