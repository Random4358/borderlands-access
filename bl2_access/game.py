"""Thin, defensive helpers over the Unreal objects we read.

Everything that touches a game property is wrapped so a missing property on one object
(or a future SDK change) degrades a single feature instead of throwing every frame.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterator

import unrealsdk
from mods_base import get_pc

try:
    from unrealsdk.unreal import WeakPointer
except ImportError:  # offline tests
    class WeakPointer:  # type: ignore[no-redef]
        def __init__(self, obj: Any = None) -> None:
            self._obj = obj

        def __call__(self) -> Any:
            return self._obj


def weak(obj: Any) -> Any:
    """Keep a game object between frames safely. The game deletes objects whenever a menu
    closes or a level loads; touching a deleted object through a plain reference crashes the
    game, but a WeakPointer just returns None."""
    return WeakPointer(obj)


def deref(ptr: Any) -> Any:
    try:
        return ptr() if ptr is not None else None
    except Exception:
        return None


UU_PER_TURN = 65536
RAD_PER_UU = 2 * math.pi / UU_PER_TURN
# Unreal units -> metres. BL2 is roughly 1 uu = 1 cm; tweak if distances feel wrong.
UU_PER_METRE = 100.0


def pc() -> Any:
    try:
        return get_pc()
    except Exception:
        return None


def player_pawn(controller: Any = None) -> Any:
    controller = controller or pc()
    try:
        return controller.Pawn if controller is not None else None
    except Exception:
        return None


def vec(x: float, y: float, z: float) -> Any:
    return unrealsdk.make_struct("Vector", X=x, Y=y, Z=z)


def rot(pitch: float, yaw: float, roll: float = 0) -> Any:
    return unrealsdk.make_struct("Rotator", Pitch=int(pitch) & 0xFFFF, Yaw=int(yaw) & 0xFFFF, Roll=int(roll))


def location(actor: Any) -> tuple[float, float, float] | None:
    try:
        l = actor.Location
        return (l.X, l.Y, l.Z)
    except Exception:
        return None


def signed_uu(v: int) -> int:
    v = int(v) & 0xFFFF
    return v - 65536 if v > 32767 else v


def view_angles(controller: Any) -> tuple[float, float]:
    """(yaw, pitch) in radians."""
    r = controller.Rotation
    return signed_uu(r.Yaw) * RAD_PER_UU, signed_uu(r.Pitch) * RAD_PER_UU


def eye_position(pawn: Any) -> tuple[float, float, float] | None:
    loc = location(pawn)
    if loc is None:
        return None
    try:
        h = float(pawn.BaseEyeHeight)
    except Exception:
        h = 60.0
    return (loc[0], loc[1], loc[2] + h)


def wrap_angle(a: float) -> float:
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


@dataclass
class Relative:
    dist: float          # unreal units
    rel_yaw: float       # radians, +right
    rel_pitch: float     # radians, +up (relative to where you look)
    elevation: float     # radians, +up (absolute, relative to horizon)
    aim_error: float     # radians between crosshair and target

    @property
    def pan(self) -> float:
        return math.sin(self.rel_yaw)

    @property
    def behind(self) -> bool:
        return math.cos(self.rel_yaw) < 0

    @property
    def metres(self) -> float:
        return self.dist / UU_PER_METRE


def relative(eye: tuple[float, float, float], yaw: float, pitch: float,
             target: tuple[float, float, float]) -> Relative:
    dx, dy, dz = target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]
    horiz = math.hypot(dx, dy)
    dist = math.sqrt(horiz * horiz + dz * dz) or 1e-6
    t_yaw = math.atan2(dy, dx)
    t_pitch = math.atan2(dz, horiz)
    vx = math.cos(pitch) * math.cos(yaw)
    vy = math.cos(pitch) * math.sin(yaw)
    vz = math.sin(pitch)
    dot = (vx * dx + vy * dy + vz * dz) / dist
    return Relative(
        dist=dist,
        rel_yaw=wrap_angle(t_yaw - yaw),
        rel_pitch=t_pitch - pitch,
        elevation=t_pitch,
        aim_error=math.acos(max(-1.0, min(1.0, dot))),
    )


def aim_rotation(eye: tuple[float, float, float], target: tuple[float, float, float]) -> tuple[int, int]:
    """(pitch_uu, yaw_uu) that looks from eye at target."""
    dx, dy, dz = target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]
    yaw = math.atan2(dy, dx)
    pitch = math.atan2(dz, math.hypot(dx, dy))
    return int(pitch / RAD_PER_UU), int(yaw / RAD_PER_UU)


VIEW_METHOD = ""        # how the view was last turned successfully (logged once)
_view_notes: set = set()


def _rotation_is(controller: Any, pitch_uu: int, yaw_uu: int) -> bool:
    try:
        r = controller.Rotation
        dp = (int(r.Pitch) - int(pitch_uu)) & 0xFFFF
        dy = (int(r.Yaw) - int(yaw_uu)) & 0xFFFF
    except Exception:
        return False
    return min(dp, 0x10000 - dp) <= 2 and min(dy, 0x10000 - dy) <= 2


def set_view(controller: Any, pitch_uu: int, yaw_uu: int) -> bool:
    """Turn your view. True only if the view really changed (read back afterwards).

    The game's SetRotation / ClientSetRotation take the call and do nothing when the mod
    manager calls them (seen in game: the view stayed exactly where it was), so the
    controller's Rotation value is written directly first; the functions are only tried if
    that didn't take."""
    global VIEW_METHOD
    r = rot(pitch_uu, yaw_uu, 0)
    tries = [("Rotation value", lambda: setattr(controller, "Rotation", r)),
             ("SetRotation", lambda: controller.SetRotation(r)),
             ("ClientSetRotation", lambda: controller.ClientSetRotation(r))]
    for name, fn in tries:
        try:
            fn()
        except Exception:
            continue
        if _rotation_is(controller, pitch_uu, yaw_uu):
            if name != VIEW_METHOD:
                VIEW_METHOD = name
                _view_note(f"view turned with the {name}")
            return True
    _view_note("couldn't turn the view: the rotation didn't change")
    return False


def _view_note(text: str) -> None:
    if text in _view_notes:
        return
    _view_notes.add(text)
    try:
        from . import trace

        trace.note(text)
    except Exception:
        pass


def clock(rel_yaw: float) -> str:
    """Direction as a clock face: 12 is straight ahead, 3 is right."""
    hour = round(math.degrees(rel_yaw) / 30) % 12
    return f"{12 if hour == 0 else hour} o'clock"


def height_word(rel: Relative) -> str:
    deg = math.degrees(rel.elevation)
    if deg > 20:
        return ", above"
    if deg < -20:
        return ", below"
    return ""


def heading_degrees(yaw: float) -> int:
    return int(round(math.degrees(yaw))) % 360


def describe(rel: Relative) -> str:
    m = rel.metres
    dist = f"{m:.0f} metres" if m >= 2 else "right next to you"
    return f"{dist}, {clock(rel.rel_yaw)}{height_word(rel)}"


# --------------------------------------------------------------------------------------
# Pawns
# --------------------------------------------------------------------------------------

def iter_pawns(controller: Any) -> Iterator[Any]:
    try:
        p = controller.WorldInfo.PawnList
    except Exception:
        return
    guard = 0
    while p is not None and guard < 4000:
        yield p
        guard += 1
        try:
            p = p.NextPawn
        except Exception:
            return


def health(p: Any) -> tuple[float, float] | None:
    for cur, mx in (("GetHealth", "GetMaxHealth"),):
        try:
            return float(getattr(p, cur)()), float(getattr(p, mx)())
        except Exception:
            pass
    try:
        return float(p.Health), float(p.HealthMax)
    except Exception:
        return None


def is_alive(p: Any) -> bool:
    try:
        if p.bDeleteMe or p.bHidden:
            return False
    except Exception:
        pass
    h = health(p)
    return h is None or h[0] > 0


def class_name(obj: Any) -> str:
    try:
        return str(obj.Class.Name)
    except Exception:
        return ""


def is_player_pawn(p: Any) -> bool:
    try:
        c = p.Controller
        if c is not None and "PlayerController" in class_name(c):
            return True
    except Exception:
        pass
    return "PlayerPawn" in class_name(p)


_is_enemy_works: bool | None = None


def is_hostile(me: Any, p: Any, treat_all_ai_as_enemies: bool) -> bool:
    global _is_enemy_works
    if p is None or me is None or p == me or is_player_pawn(p):
        return False
    if _is_enemy_works is not False:
        try:
            result = bool(me.IsEnemy(p))
            _is_enemy_works = True
            return result
        except Exception:
            _is_enemy_works = False
    return treat_all_ai_as_enemies


def is_friendly_npc(me: Any, p: Any) -> bool:
    """A friendly, non-player character - only when the game can actually tell friend from foe.
    If IsEnemy isn't available we return False, so enemies never get the friendly chime."""
    global _is_enemy_works
    if p is None or me is None or p == me or is_player_pawn(p):
        return False
    if _is_enemy_works is False:
        return False
    try:
        result = not bool(me.IsEnemy(p))
        _is_enemy_works = True
        return result
    except Exception:
        _is_enemy_works = False
        return False


def usable_target(controller: Any) -> Any:
    """What the game says the player can 'use' right now (the object behind the Use prompt),
    or None if this isn't exposed. Tries the likely property names."""
    for name in ("CurrentUsableObject", "CurrentInteractionIcon", "CurrentUseTarget", "UsableObject"):
        try:
            v = getattr(controller, name)
        except Exception:
            continue
        if v is not None and not isinstance(v, (int, float, str, bool)):
            return v
    return None


def pretty(raw: str) -> str:
    raw = re.sub(r"_\d+$", "", raw)
    raw = re.sub(r"^(Willow|Gd_|GD_|Pawn_|Char_|AIPawn_)", "", raw)
    raw = raw.replace("_", " ")
    raw = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", raw)
    return raw.strip() or "Unknown"


def display_name(obj: Any) -> str:
    for getter in (
        lambda o: o.AIClass.DefaultDisplayName,
        lambda o: o.GetShortHumanReadableName(),
        lambda o: o.Inventory.GetShortHumanReadableName(),
        lambda o: o.InteractiveObjectDefinition.Name,
        lambda o: o.PlayerReplicationInfo.PlayerName,
    ):
        try:
            v = getter(obj)
            if v:
                v = str(v)
                return pretty(v) if "_" in v else v
        except Exception:
            continue
    return pretty(class_name(obj))


# Which line test works in this game: "fast" (Actor.FastTrace), "trace" (Actor.Trace), or None
# until the first test. Chosen by trace_self_test() and by errors; logged once.
TRACE_MODE: str | None = None
_trace_notes: set[str] = set()
# The object that runs line tests. In Borderlands 2 a trace run by the player's own character
# collides with that character's body, so every line starting inside you looks blocked. The
# self-check picks another object (your controller or the level's WorldInfo) when that happens.
TRACE_VIA: Any = None       # WeakPointer to the chosen object, or None to use whatever is passed
TRACE_VIA_NAME = "character"
# Last resort when every object's trace hits your body: start lines just outside it instead.
BODY_PTR: Any = None        # WeakPointer to your character while this is in use
BODY_CLEAR = 45.0           # uu from your centre that's outside your body


def _trace_note(text: str) -> None:
    if text in _trace_notes:
        return
    _trace_notes.add(text)
    try:
        from . import trace

        trace.note(text)
    except Exception:
        pass


def _caller(actor: Any) -> Any:
    if TRACE_VIA is not None:
        via = deref(TRACE_VIA)
        if via is not None:
            return via
    return actor


def _outside_body(start: tuple, end: tuple) -> tuple[tuple, tuple]:
    """Move a line that starts inside your body so it starts just outside it."""
    body = deref(BODY_PTR) if BODY_PTR is not None else None
    loc = location(body) if body is not None else None
    if loc is None:
        return start, end
    try:
        half = float(body.CylinderComponent.CollisionHeight)
    except Exception:
        half = 90.0
    if math.hypot(start[0] - loc[0], start[1] - loc[1]) > BODY_CLEAR or abs(start[2] - loc[2]) > half + 5:
        return start, end
    dx, dy = end[0] - start[0], end[1] - start[1]
    d = math.hypot(dx, dy)
    if d > 1:           # a sideways line: begin it where it leaves your body
        k = min(1.0, BODY_CLEAR / d)
        return (start[0] + dx * k, start[1] + dy * k, start[2] + (end[2] - start[2]) * k), end
    # straight up or down from inside you: test the same line just beside you
    return (start[0] + BODY_CLEAR, start[1], start[2]), (end[0] + BODY_CLEAR, end[1], end[2])


# Ways of asking the game whether a line is clear. Which works depends on how the SDK passes
# arguments to these engine functions, so the self-check tries them all and keeps one that
# gives sensible answers (floor below you blocked, open air clear). Each returns True = clear.
def _hit_of(r: Any) -> Any:
    return r[0] if isinstance(r, tuple) else r


def _direct(c: Any, a: tuple, b: tuple) -> bool:
    from .native_trace import direct

    return direct.fast_trace(c, a, b)


TRACE_METHODS: dict[str, Any] = {
    "direct engine call": _direct,   # native_trace.py: the engine's own code, not via the SDK
    "FastTrace(end, start)": lambda c, a, b: bool(c.FastTrace(vec(*b), vec(*a))),
    "FastTrace(TraceEnd=, TraceStart=)": lambda c, a, b: bool(c.FastTrace(TraceEnd=vec(*b), TraceStart=vec(*a))),
    "FastTrace(end, start, extent, complex)": lambda c, a, b: bool(c.FastTrace(vec(*b), vec(*a), vec(0, 0, 0), False)),
    "Trace(TraceEnd=, TraceStart=)": lambda c, a, b: _hit_of(c.Trace(TraceEnd=vec(*b), TraceStart=vec(*a), bTraceActors=False)) is None,
    "Trace(end, start)": lambda c, a, b: _hit_of(c.Trace(vec(*b), vec(*a), False)) is None,
    "Trace(outs, end, start)": lambda c, a, b: _hit_of(c.Trace(vec(0, 0, 0), vec(0, 0, 0), vec(*b), vec(*a), False)) is None,
}
TRACE_METHOD = "FastTrace(end, start)"


def _fast(actor: Any, start: tuple, end: tuple) -> bool:
    if BODY_PTR is not None:
        start, end = _outside_body(start, end)
    return TRACE_METHODS[TRACE_METHOD](_caller(actor), start, end)


def _full(actor: Any, start: tuple, end: tuple) -> bool:
    return TRACE_METHODS["Trace(outs, end, start)"](_caller(actor), start, end)


def fast_trace(actor: Any, start: tuple[float, float, float], end: tuple[float, float, float]) -> bool | None:
    """True if the line is clear of world geometry, False if something's in the way, None if no
    way of tracing works. Uses the method and object the self-check chose."""
    global TRACE_MODE, TRACE_METHOD
    try:
        result = _fast(actor, start, end)
    except Exception as e:  # noqa: BLE001
        _trace_note(f"line test {TRACE_METHOD} failed: {type(e).__name__}: {e}")
        # Until the self-check has chosen, try the other ways of asking.
        for name in TRACE_METHODS:
            if name == TRACE_METHOD:
                continue
            try:
                result = TRACE_METHODS[name](_caller(actor), start, end)
            except Exception:
                continue
            TRACE_METHOD = name
            break
        else:
            return None
    if TRACE_MODE is None:
        TRACE_MODE = "fast"
    return result


FLOOR_SEEN = False  # a self-check has found a method that gives sensible answers


def trace_self_test(pawn: Any) -> str:
    """Try every way of tracing (each method, run by your character, your controller or the
    level's WorldInfo) and keep the first that gives sensible answers here: the floor below you
    blocked, and open air above you or in some direction around you clear. Everything is
    logged. If none does (you might be in the air or boxed in), the caller tries again later."""
    global TRACE_MODE, FLOOR_SEEN, TRACE_METHOD, TRACE_VIA, TRACE_VIA_NAME, BODY_PTR
    loc = location(pawn)
    if loc is None:
        return "no position"
    try:
        v = vec(1.5, 2.5, 3.5)
        _trace_note(f"line test: vectors arrive as ({v.X}, {v.Y}, {v.Z})")
    except Exception as e:  # noqa: BLE001
        _trace_note(f"line test: can't make vectors: {e}")
    callers = [("character", pawn)]
    for name, getter in (("controller", lambda: pawn.Controller), ("world", lambda: pawn.WorldInfo)):
        try:
            obj = getter()
            if obj is not None:
                callers.append((name, obj))
        except Exception:
            pass
    dirs = [(math.cos(math.radians(k)), math.sin(math.radians(k))) for k in range(0, 360, 45)]
    report, best = [], None
    BODY_PTR = None
    for cname, obj in callers:
        for mname, fn in TRACE_METHODS.items():
            try:
                floor = fn(obj, loc, (loc[0], loc[1], loc[2] - 3000))
                sky = fn(obj, loc, (loc[0], loc[1], loc[2] + 4000))
                around = sum(bool(fn(obj, loc, (loc[0] + dx * 1500, loc[1] + dy * 1500, loc[2]))) for dx, dy in dirs)
            except Exception as e:  # noqa: BLE001
                report.append(f"{cname} {mname}: error {type(e).__name__}")
                continue
            ok = floor is False and (sky is True or around > 0)
            report.append(f"{cname} {mname}: floor {'blocked' if floor is False else 'clear'}, "
                          f"sky {'clear' if sky else 'blocked'}, {around}/8 around clear{' OK' if ok else ''}")
            score = (sky is True) + around
            if ok and (best is None or score > best[0]):
                best = (score, cname, obj, mname)
    for line in report:
        _trace_note("line test candidate: " + line)
    if best is None:
        verdict = "no method gave sensible answers here; will check again"
        _trace_note(f"line test self-check: {verdict}")
        return verdict
    _score, cname, obj, mname = best
    TRACE_METHOD, TRACE_MODE, FLOOR_SEEN = mname, "fast", True
    TRACE_VIA_NAME = cname
    TRACE_VIA = None if cname == "character" else weak(obj)
    verdict = f"{mname} via the {cname}"
    _trace_note(f"line test self-check: using {verdict}")
    return verdict


def move_intent(pawn: Any, controller: Any = None) -> tuple[float, float] | None:
    """Unit (x, y) direction you're pushing the stick or movement keys, or None if you aren't.
    This is what you're trying to do, which still works when something stops you moving."""
    try:
        a = pawn.Acceleration
        m = math.hypot(a.X, a.Y)
        if m > 1:
            return (a.X / m, a.Y / m)
    except Exception:
        pass
    try:
        pi = controller.PlayerInput
        fwd, strafe = float(pi.aForward), float(pi.aStrafe)
        if abs(fwd) + abs(strafe) > 0.01:
            yaw = view_angles(controller)[0]
            x = fwd * math.cos(yaw) - strafe * math.sin(yaw)
            y = fwd * math.sin(yaw) + strafe * math.cos(yaw)
            m = math.hypot(x, y)
            return (x / m, y / m) if m else None
    except Exception:
        pass
    return None


def speed(pawn: Any) -> float:
    """Horizontal speed in uu per second (0 if unknown)."""
    try:
        v = pawn.Velocity
        return math.hypot(v.X, v.Y)
    except Exception:
        return 0.0


def feet_z(pawn: Any) -> float | None:
    loc = location(pawn)
    if loc is None:
        return None
    try:
        return loc[2] - float(pawn.CylinderComponent.CollisionHeight)
    except Exception:
        return loc[2] - 90


def ground_z(pawn: Any, x: float, y: float, top: float, depth: float = 400.0) -> float | None:
    """Height of the ground at (x, y), searched downward from `top`, to within about 2 uu.
    None if there's nothing within `depth` (or tracing doesn't work)."""
    if fast_trace(pawn, (x, y, top), (x, y, top - depth)) is not False:
        return None
    lo, hi = top - depth, top
    for _ in range(8):
        mid = (lo + hi) / 2
        if fast_trace(pawn, (x, y, hi), (x, y, mid)) is False:
            lo = mid          # the surface is between mid and hi
        else:
            hi = mid
    return (lo + hi) / 2


def blockage(pawn: Any, angle: float, jump_height: float, reach: float = 120.0) -> dict:
    """What's in the way in direction `angle` (radians): a low obstacle you could jump, a wall,
    and whether the ways 60 degrees to each side are open. Uses line tests at knee, jump and
    chest height."""
    loc = location(pawn)
    feet = feet_z(pawn)
    if loc is None or feet is None:
        return {}
    x, y = loc[0], loc[1]

    def line(a: float, height: float, r: float) -> bool | None:
        return fast_trace(pawn, (x, y, feet + height), (x + math.cos(a) * r, y + math.sin(a) * r, feet + height))

    def floor_at(a: float, r: float) -> bool:
        px, py = x + math.cos(a) * r, y + math.sin(a) * r
        return fast_trace(pawn, (px, py, feet + 30), (px, py, feet - 300)) is False

    knee = line(angle, 40, reach)
    if knee is None:
        return {}
    top = line(angle, jump_height, reach)
    chest = line(angle, 130, reach)

    def open_side(sign: int) -> bool:
        a = angle + sign * math.radians(60)
        return bool(line(a, 40, 200)) and bool(line(a, 130, 200)) and floor_at(a, 150)

    def landing() -> bool:
        """Somewhere to land: ground on top of (or past) the obstacle, no higher than you can
        jump, and not still rising steeply just past it (a slope too steep to stand on).
        A steep rock face is clear at jump height too, but there's nothing to land on."""
        hs = []
        for r in (reach, reach + 60):
            if line(angle, jump_height + 10, r) is not True:
                return False      # a face rising past jump height before there: nowhere to land
            px, py = x + math.cos(angle) * r, y + math.sin(angle) * r
            g = ground_z(pawn, px, py, feet + jump_height + 10, depth=jump_height + 90)
            if g is None:
                return False
            hs.append(g)
        return hs[1] - hs[0] <= 50     # not still rising steeply (a slope too steep to stand on)

    jumpable = knee is False and top is True and chest is True and landing()
    return {
        "knee_blocked": knee is False,
        "jumpable": jumpable,
        "wall": knee is False and not jumpable,
        "left_open": open_side(-1),
        "right_open": open_side(1),
    }


def openings(pawn: Any, reach: float = 250.0, step_deg: int = 30) -> list[float]:
    """Directions (radians) all the way round you that are clear at knee and chest height for
    `reach` and have floor, i.e. ways you could walk."""
    loc = location(pawn)
    feet = feet_z(pawn)
    if loc is None or feet is None:
        return []
    x, y = loc[0], loc[1]
    out = []
    for k in range(0, 360, step_deg):
        a = math.radians(k)
        ex, ey = x + math.cos(a) * reach, y + math.sin(a) * reach
        if (fast_trace(pawn, (x, y, feet + 45), (ex, ey, feet + 45)) is True
                and fast_trace(pawn, (x, y, feet + 130), (ex, ey, feet + 130)) is True
                and fast_trace(pawn, (ex, ey, feet + 30), (ex, ey, feet - 300)) is False):
            out.append(a)
    return out


_sight_logged = 0


def in_view(controller: Any, target: Any, rel: "Relative") -> bool:
    """Whether you can actually see the target: from when the game last drew it on screen.

    The game skips drawing things hidden behind walls and cover (occlusion culling), so
    something in front of you that hasn't been drawn in the last moment is behind something.
    Off screen (behind you, far to the side), the game doesn't draw it whatever is in the way,
    so it counts as seen rather than wrongly calling it hidden. (The game's own LineOfSightTo
    doesn't work through the mod manager: it said everything was behind cover.)"""
    global _sight_logged
    try:
        now = float(controller.WorldInfo.TimeSeconds)
    except Exception:
        return True
    last = None
    for get in (lambda: target.LastRenderTime, lambda: target.Mesh.LastRenderTime):
        try:
            t = float(get())
        except Exception:
            continue
        last = t if last is None else max(last, t)
    if last is None:
        return True
    # Well inside the screen. Aiming down sights zooms in, and then only what's near the
    # crosshair is drawn, so the area that counts shrinks with the field of view.
    try:
        fov = float(controller.FOVAngle)
    except Exception:
        fov = 90.0
    if not 1.0 <= fov <= 170.0:
        fov = 90.0
    on_screen = math.degrees(rel.aim_error) <= min(30.0, fov * 0.4)
    seen = (now - last) < 0.3 if on_screen else True
    if _sight_logged < 6 and on_screen:
        _sight_logged += 1
        try:
            from . import trace

            try:
                los = controller.LineOfSightTo(target)
            except Exception as e:  # noqa: BLE001
                los = f"error {type(e).__name__}"
            trace.note(f"sight: {class_name(target)} {rel.dist / 100:.0f} m ahead: last drawn {now - last:.2f} s ago "
                       f"-> {'seen' if seen else 'behind cover'}; the game's LineOfSightTo said {los!r}")
        except Exception:
            pass
    return seen


def line_of_sight(controller: Any, target: Any) -> bool:
    try:
        return bool(controller.LineOfSightTo(target))
    except Exception:
        return True


def world_actors(class_names: list[str]) -> list[Any]:
    """Live actors of the given classes in the current map (skips templates/defaults)."""
    out = []
    for cn in class_names:
        try:
            objs = unrealsdk.find_all(cn, exact=False)
        except Exception:
            continue
        for o in objs:
            try:
                path = o._path_name()
                if "Default__" in path or ".TheWorld:" not in path:
                    continue
                if o.bDeleteMe:
                    continue
                out.append(o)
            except Exception:
                continue
    return out


_MAP_NAMES = {
    "Glacial_P": "Windshear Waste",
    "SouthernShelf_P": "Southern Shelf",
    "Sanctuary_P": "Sanctuary",
    "Sanctuary_Hole_P": "Sanctuary",
    "Ice_P": "Three Horns Divide",
}


def map_name(controller: Any) -> str:
    try:
        raw = str(controller.WorldInfo.GetMapName(False))
    except Exception:
        return ""
    return _MAP_NAMES.get(raw, pretty(re.sub(r"_P$", "", raw)))
