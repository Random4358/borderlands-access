# Changelog

## Unreleased

- **"Jump over" only when you can land**: the blocked message said "Low obstacle. Jump over" whenever the line at
  jump height was clear, even in front of a rock face rising past jump height just behind a low lip (below
  Claptrap's raised area). It now also checks there's somewhere to land; otherwise it says "Blocked" and the way
  through.
- **Faster surveys**: a level's height range ignores the few objects the game parks far below the map.
- **Surveyed level maps**: routes can now come from a map of the whole level, measured ahead of time with the game's own
  line tests: every floor you can stand on, one metre apart, and where you can walk, jump up or drop down between them.
  When a level has one, the beacon routes over it first (it works even before the mod's line tests are ready).
  Maps ship with the mod (nav_maps\), and any level without one is surveyed in the background while you play
  ("Survey levels in the background", General options). Console: bla_survey surveys the level you're in at full
  speed; bla_survey all loads and surveys every level in turn, for preparing a release.
- **Level data recorded**: the first time you enter a level, a few seconds after it loads, the mod writes its mission
  logic (the level script: events, actions, their links and comments), the objects that tie level things to
  missions, and everything placed in it, to logs\levels\<level>.jsonl; and once per session every mission, stage and
  objective to logs\levels\_missions.jsonl. Spread over frames so the game doesn't stall. "Record level data" in the
  General options; the bla_level console command records the current level again.
- **Objectives point at the right thing**: the game can leave a finished objective's marker up (the Defend Claptrap
  marker stays during Find new gear, over open ground). The mod used to call it by the current objective's name and
  lead you there. Now it keeps its own name, says it's finished, and isn't used for guidance. Instead the mod asks
  the game which objects are tied to the current objective (the chest to open, the switch to press) and points the
  Quest objectives entries and the beacon at them.
- **Floating markers go on the ground**: a marker with nothing at it can float well above open ground (Find new gear is
  3.5 m up over flat ground). The place to go is now the ground right below it, so you arrive there instead of being
  told it's above you and sent looking for a way up. A marker on a ledge or an upper floor stays where it is.
- **What an objective needs is recorded**: once per objective, its definition and every usable thing, pickup and
  character within 40 m of its marker go to logs\objectives.txt.
- **Beacon no longer points through walls near the end of a route**: standing beside a wall with the end of the route
  just behind it, the beacon could take the far side as where you were on the route and point straight through. Where
  you are on a route is now tracked forward from where you were.
- **Marker surroundings recorded**: near a marker well above or below you, the mod writes a height map of the ground
  around it, the walls between, nearby objects and known paths to logs\marker_probe.txt, once per marker, so routes
  to awkward markers can be fixed.
- **Markers above you** (Find new gear): instead of "Look for a way up", the mod says what it knows: the way up it found
  (its length and jumps, and the beacon leads there), or where learned paths reach the marker's height nearby (and the
  beacon leads there first), or that it's still searching and will say what it finds.
- **Route searches keep up with you**: a search begun far away is started again from where you are once you're much
  closer (a tester stood 3 m from a raised marker while the search begun 70 m back was still going). Searches also get
  more line tests per frame, up to 4 ms' worth, so long searches finish sooner.
- **Cutscene descriptions**: what happens on screen is described during cutscenes, between the lines of dialogue.
  Written so far for the opening intro and the Marcus, Scooter, Tannis and Dr. Zed introduction videos, from frames of
  the game's own video files. Videos are timed from when they start; scenes the engine plays live are timed by their own
  playback position. On by default ("Cutscene descriptions", Cutscenes options).
- **Cutscene capture**: an option for helping write more descriptions. During cutscenes it takes a screenshot every
  second and logs which cutscene each belongs to.
- How the game starts its videos and scenes isn't known for certain yet, so the mod watches several ways and logs which
  one fires ("cutscene:" lines in diagnostic.log, and logs\cutscene_classes.txt).

## 0.2.1

From a tester's reports:

- **Menus**: the move sound only plays when the highlight actually moves, so there's no click at the end of a list.
- **Character select**: says how to choose: move to hear the other characters, A or Enter to choose, B or Escape to go
  back.
- **Screens without a reader of their own**, such as the licence and privacy policy: the mod says the screen's name and how
  to leave it, reads any text the game puts on it, and logs the screen so it can be supported properly.
- **Quieter by default**: the master cue volume starts at 45% instead of 80%, to sit under the game's own sound. Saved
  settings are kept.
- **No high-pitched loot tones**: weapons and gear now sit between about 1 and 1.6 kHz instead of up to 3 kHz, with softer
  overtones, and quest items use a low chord. Hearing loss usually affects high frequencies first.
- **Handing in missions**: use assist now also talks to the character the "Talk to" prompt just named, so you can hand in
  a mission (for example My First Gun, to Claptrap) without aiming at them. A mission that's ready to hand in says how.

Aiming with the enemy tones, which felt slower than lock-on:

- **Clear in the last few degrees**: the tone is only centred when your crosshair is within the enemy's width. Even
  slightly off, it jumps a third of the way to that side, and the pitch jumps a semitone if you're a little high or
  low. Before, the last few degrees all sounded nearly centred and level.
- **Pulse speeds up as you close in**: a slow pulse within about 15 degrees, a quicker, brighter one within about 6, then
  the buzzing on-target tone.
- **Faster to follow your aim**: about 40 to 80 ms of sound is queued instead of 80 to 160 ms.

The beacon, which a tester found swinging from side to side and all around them as soon as they walked:

- **Aims ahead, not beside you**: along a known path the beacon used to aim at the nearest path point. A metre to one
  side of the path, that point is beside you, so the tone swung left and right as you passed each one, and sometimes
  behind you. It now aims up to about 10 m ahead: as far as you can walk straight (when line tests work), or as far as
  the path runs straight. It still doesn't cut corners, and it only ever moves forward.
- **Keeps the route it found**: a route that reaches the target is no longer worked out afresh every few seconds, so
  it can't suddenly switch to a different way. It's re-planned only when you leave it, stop making progress, or get
  stuck.

## 0.2.0

- **Line tests that work**: the game's own line tests give fixed answers through the mod manager, so the mod now calls
  the engine's line test code directly (an experimental setting, on by default, with a crash guard that switches it off
  if the first call ever fails). Wall clicks, ledge warnings, jump cues, the "blocked" messages and the route planner
  work again.
- **Routes**:
  - The route planner climbs: stairs and ramps, ledges low enough to jump onto, and drops down, saying "Jump up here" or
    "Drop down here". A marker on a ledge is only reached at its height.
  - Learned paths: where you, enemies and NPCs walk is saved for each level and used for routes, along with the level's
    path nodes. The mod comes with starter paths for Windshear Waste, so a new install doesn't start from nothing; what
    you learn is added to them.
  - Corners are no longer cut so tightly that you snag on them.
- **Missions**: the readout says the objectives of the mission's live stage ("Now: …") with that stage's summary, instead
  of every unfinished objective. Markers are named by the live objective. If a marker is above or below you, you're told
  how far and what's near it, instead of a false "Arrived"; arriving says what's there.
- **Combat**:
  - Lock-on aim and aim assist now turn your view (the game's own turn function did nothing), and pick an enemy even
    when you're zoomed in.
  - Cover is judged from what the game actually draws.
  - While enemy tones play, the beacon and object sounds step back.
- **Sounds**:
  - Loot sounds are steady tones, not beeps. Weapons ring and gear has a hollow tone, both rising in pitch with rarity.
    Ammo, health, money and quest items each have their own sound, and no object sound overlaps the beacon's pitch.
  - New "Loot sound style" option: the game's own drop sounds on repeat instead of steady tones.
  - The beacon is the loudest sound outside a fight.
- **Containers**: opened containers drop off the scanner and stop sounding. The mod learns the game's own "opened" marker.
- **Interaction**:
  - Prompts measure distance across the floor, so things right in front of you are announced.
  - New "Use assist" setting: Use opens the announced object even if your crosshair isn't quite on it.
  - Within reach but not facing it, you're told which way to turn.
- **Controls**: modifier + B reads your status (health, shield, weapon and ammo, level and experience, money, eridium,
  unspent skill points), and modifier + X repeats the last speech. The X button is recognised properly.
- **Skill tree**: "Skills" is said once instead of on every button press. Each skill reads your points, what it does and
  its numbers, and the tab says how many points you have to spend.
- **Settings**: every setting has an explanation, read after its name and value.
- **Fixes**: the mod failing to load (0.2.0 development builds), enemies wrongly reported as behind cover, a wrongly
  learned drop sound, and "Arrived" not triggering at objects at floor level.

## 0.1.0

First release.

- **Speech**: NVDA output through Prism, using a 64-bit helper process, because Borderlands 2 is 32-bit.
- **Menus read aloud**: the main, pause and options menus, sliders and spinners, dialogs, the character select screen with
  class descriptions, and status menu tab names. The inventory, vendors and bank read the full item card: name, rarity,
  type, level, stats with better, worse or same comparisons, special effects, value and requirements. The skill tree reads
  each skill's name, points and description.
- **Combat**:
  - Steady directional enemy tones that track your aim. Pitch shows whether an enemy is above or below your crosshair,
    and the tone turns to a fast buzzing pulse when your crosshair is on the enemy.
  - Lock-on aim, as an alternative to aim assist.
- **World sounds**: steady directional sounds for loot by type, containers, interactive objects and quest items. Wall,
  ledge and jump cues, NPC chimes, and a low-health heartbeat.
- **Navigation**:
  - A scanner with categories, including quest objectives with map markers.
  - A steady beacon with an "on course" tone, which follows the game's walking route where the level has one.
  - Lock-on navigation, which turns you to face the objective.
  - Interaction prompts that name the button to press.
- **Settings**: a spoken accessibility settings menu (press the modifier three times) and a sound glossary with a 0–300%
  volume for every sound.
- **Installer**: installs the mod manager v3.8 (checksum-verified), checks the Visual C++ runtime and Python, installs
  the mod, and sets Steam to skip the 2K launcher.
