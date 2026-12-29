# Maps (`forge_map`)

The map modality generates and edits top-down game maps and exports them to Godot 4, Unity, Unreal Engine 5 and
Tiled. A map is one JSON document (`map.json`, format `asset-forge-map/1`). It holds terrain, materials, paths,
regions, objects and scatter rules. Everything else, including the render, heightmap, terrain mesh, scatter instances
and engine packages, is rebuilt from that document, so a map stays editable after it is created.

## Quick start

- **Web UI:** in a project, click **New map**. Pick a layout (template), a theme, the size, the lane count and the
  density, and optionally a fill prompt. Click **Generate**, edit, then **Create map**. The asset page shows the
  top-down view, the 3D terrain and the validators. The **Edit map** tab opens the editor; the expand button opens it
  full page.
- **CLI:**

  ```bash
  forge map templates
  forge map new my-project --template moba --theme gothic_victorian --size 160 --lanes 3 --name arena
  forge map fill my-project arena "graves near the river, gas lamps along the lanes, fog"
  forge map validate my-project arena
  forge map export my-project arena --engine all --out ./exports/arena
  forge map render map.json -o map.png
  ```

- **Agents (MCP):**
  - `map_catalog` lists templates, themes, kinds, material presets and fill presets.
  - `run_pipeline` with `map.generate`, `map.build`, `map.fill`, `map.link` or `map.textures`.
  - `map_get` returns the document, the validation report and the preview.
  - `map_asset_plan` lists the generation jobs for the assets the map is missing.
  - `export_asset` with `map.godot`, `map.unity`, `map.unreal`, `map.tiled` or `map.topdown`.

## Layouts

Besides the empty map, the landscapes, the town, the arena and the three-lane `moba`, these layouts are made for one kind of game. Each has its own checks in the
validators (every site reachable, enough room to dodge, checkpoints in order...):

- **`moba_vr`**: a vertical arena for headsets, mirrored left/right. One route climbs a ridge, the other goes down a
  canyon, and an optional third crosses the center. The center is a floating island over a crater, a crater, a plateau
  or a temple. Jump pads, tunnels and lookout islands link the levels; slopes are gentle and lanes wide.
- **`battle_royale`**: 6, 9 or 12 named places joined by roads, on an island or on land closed by cliffs, with loot,
  vehicles, supply drops and a safe area that shrinks in circles (`zones`). Every place can be reached on foot.
- **`shooter`**: attack against defense on two or three sites, with main routes, a middle and connectors.
- **`capture`**: two bases and three ways between them, with flags to steal or points to hold.
- **`racing`**: a closed track with a start grid, checkpoints, barriers and stands.
- **`tower_defense`**: winding enemy paths to the core and places to build towers along them.
- **`dungeon`**: rooms and corridors cut into rock, with treasure at the dead ends and a boss room.
- **`open_world`**: a mountain with a cave, a river with waterfalls, forests, ore and places to explore.
- **`vr_arena`**, **`vr_waves`**, **`vr_climb`**, **`vr_hub`**: for headsets: a small arena shooter, a wave shooter around a
  platform, a climb in steps with checkpoints, and a social plaza. Distances, slopes and cover heights suit a headset.

A layout lists its own options (center, floating islands, tunnels, places...) in `map_catalog` and in the New map page.

## Shape and body

A map is a square unless it has an `outline` (its shape seen from above) or a `body` (what is under the ground).

- **Shapes:** rectangle (width and length apart), circle (an ellipse when they differ), triangle, regular polygon, ring,
  or a drawing (`custom`): closed lines whose points are shares (0..1) of the map's width and length, straight or
  `smooth`. A line inside another is a hole, one outside is another piece.
- **Bodies:** `none`, `plate` (a thin sheet that follows the ground), `block` (flat bottom: as thick as it is wide, a
  square map is a cube and a round one a cylinder) and `floating` (the root of a floating island). The walls
  show a cut of the ground (topsoil, layers of earth, then rock, in the colors of the map's rock and dirt) or take any
  other material. `around: water` is a sea to the horizon; `spill` lets rivers fall off the edge. The top is what is played;
  gravity points down.
- **Where a drawing comes from** (**Draw or trace...**): freehand or point by point; a picture (its transparency, its
  background color, its dark or its light parts, with a tolerance); an SVG file; a 2D asset of the project; or
  a country or state, when the optional outlines (Natural Earth, public domain, about 5 MB) are downloaded in **Setup**.
- **Editor:** Properties > Shape changes the outline, the size (what is on the map stays in place or stretches along)
  and the body. What ends up outside is listed, with a button that removes it; undo goes back. The **Shape** tool (M)
  edits the drawing on the map.
- **Layouts:** the empty map, the island, battle royale, dungeon and open world follow the shape. The others, with a
  fixed plan (MOBA, arenas, VR...), stand in the largest square inside it and say which size they need when it is too small.
- **What ends at the outline:** ground, paint, scatter, water, navigation, validators, renders, the 3D view, walking (one
  falls and comes back) and the engine packages. Godot gets the cut mesh. Unity gets a Terrain with holes plus a mesh of
  the strip at the edge, Unreal a Landscape with holes and the strip at the edge, Tiled an object layer with the outline.

```bash
forge map new battle_royale --project my-project --size 600 --shape circle --body block --thickness 600
forge map new open_world --project my-project --size 800 --outline my-silhouette --body floating
```

Agents set the same through `map.generate` (`shape`, `size`, `length`, `sides`, `rings`, `outline_asset`,
`ready_outline`, `body`, `thickness`), and change a map that exists with `map.shape`.

## Pipelines

| id | what it does |
| --- | --- |
| `map.generate` | Template + theme + parameters (+ optional fill prompt) → new map. Uses the project palette to tint the theme. |
| `map.build` | Builds a map from a document (`doc`), or rebuilds the input map. The editor saves through this. |
| `map.shape` | Changes the outline, the body or the size of a map (see [Shape and body](#shape-and-body)); lists or removes what falls outside. |
| `map.fill` | Adds scatter rules and lighting from a prompt (English or Portuguese; optional rewrite with the local LLM). |
| `map.link` | Sets assets per kind (`tower`, or `tower:team_a` for one team). |
| `map.textures` | Generates a seamless texture per material (GPU), so engine exports use real textures. The prompt is the material's `prompt` plus the project style; the theme is left out, because its trees and buildings end up painted on the ground. Describe the surface, not the place: "soil covered in dry brown needles" instead of "pine forest floor", which draws plants. Loose ground (presets grass, dirt, mud, gravel, sand, moss, leaves, snow) is generated from noise in the material's `color`, so keep color and prompt in agreement; the other presets are laid out from the prompt. |

Each version stores:

- `map.json`, the primary file
- `topdown.png`, the preview
- `base.png`, the render without objects
- `heightmap.png`, a 16-bit heightmap
- `terrain.glb`, the terrain mesh with its albedo
- `scatter.json`, the scatter instances
- `nav.png`, the navigation overlay (see [Navigation](#navigation))
- `report.json` and `report.md`, the validators
- `textures/` for generated textures

## The editor

The editor is a canvas, a tool bar and side panels. It has these tools:

| Tool | Key | What it does |
| --- | --- | --- |
| Select/move | V | Click an item to select it. Drag to move objects, path or region points, or whole shapes. |
| Object | O | Places objects. They face the map center by default. |
| Path | P | Draws a lane, road, trail, river, stream, wall or fence. |
| Region | G | Draws a base, jungle, water, forest, brush, exclusion or other region. |
| Floating island | I | Drag from the center to the edge. |
| Bridge | U | Drag from one end to the other. Each end sits on an island or on the ground. |
| Tunnel | N | Drag from mouth to mouth, or click a winding route. |
| Sculpt | S | Raises, lowers, flattens or smooths the terrain, or drags a ramp from one end to the other. |
| Paint | B | Paints a material. |
| Tiles | T | Paints terrain cells on a grid (2 m by default); edges between cells are auto-tiled with a 16-tile corner set. The first stroke creates the tile layer, edited under Properties > Tiles. |
| Shape | M | Moves the points of the map's outline; draws pieces and holes freehand or point by point (2D). |
| Pan | H | Moves the view. The middle button and Space also pan. |

Editing:

- **Symmetry:** none, point (MOBA), mirror left/right, mirror top/bottom, or diagonal. New items, moves and strokes are
  mirrored. A mirrored object gets the other team. Hold Alt while dragging to move one side only.
- **Keys:** Undo/redo with Ctrl+Z and Ctrl+Shift+Z or Ctrl+Y. Rotate with R and Shift+R. Delete with Del. Leave a
  draft with Esc.
- **Live preview:** the server renders the map again about half a second after each change. The validators badge
  shows errors at once.

Terrain fields worth knowing when writing a document by hand or with an agent:

- **Order:** generator, erosion, regions with a `height`, `terrain.ops`, paths, then raised walls. Heights in regions and
  ops are 0..1 of `terrain.height_scale`; everything is cut at 1, so leave room above the highest ground for walls.
- **Ramp:** `{"type": "ramp", "points": [[x, y], [x, y]], "radius": 3, "height_from": 0.2, "height_to": 0.6}` in
  `terrain.ops` climbs in a straight line. `radius` is half the width; `feather` (meters, default a quarter of the
  radius) is the soft edge outside it. The ends are square. An empty height joins the ground at that end. More than two
  points bend the ramp, with the slope constant along its length.
- **Wall height:** `height` (meters, default 0) on a `wall` path raises the terrain along the line at the path's width.
  It is painted with the path's `material`, or the map's rock material when that is empty, and lit like the terrain.
  Walls narrower than one terrain sample (size / (`resolution` - 1)) come out one sample wide.
- **Jump pad:** an object of kind `jump_pad` with `props.target = [x, y]` (map meters) draws a dashed arc to its landing
  point in the renders and the 2D editor. `mapdata.json` in the engine packages carries it as `target_x`, `target_y` and
  `target_height`, in map meters, and the Godot scene as `metadata/target` (a Vector3 in scene space). `portal` and `heal` are the other gameplay devices.

### Rivers, waterfalls and water

A `river` or `stream` path digs its own bed. The water never stands above the ground around it: at each point the surface
is at the lowest ground across the river, minus `bank`, and it only goes down along the way. Select the river to edit it:

- **Depth** (`carve`): meters of water, dug under the surface. **Bank** (`bank`): from the ground down to the water.
- **Stretches** (`sections`): from `at` (0 to 1 of the length) to the next one, each with its own `width` and `depth`.
- **Waterfall:** `drop` in a stretch lowers the water by that many meters where it starts. The bed below stays lower, so
  the rest of the river is dug deeper when the ground does not fall by itself. The 3D view and the engines get the
  falling sheet and foam.
- **Rocks:** **Put stones in the river** adds scatter rules, in the bed (`along_path`) or around the falls (`falls`).
- **Texture on the water:** `water_material` draws one of the map's materials on the surface, with `water_opacity`.
  `flow` moves it, in meters per second. Ready-made looks: water, swamp, lava and ice; an image from any project works too. Water regions have the same
  fields, with `depth` instead of `carve`.
- **Crossings:** lanes and roads cross on fords. With `fords` off they leave the gap, for a bridge.

### Floating islands, bridges and tunnels

- **Island** (`islands`): an outline with an `altitude` (empty = just above the highest ground below it), a `thickness`
  and a rocky underside. Objects and scatter stand on it through `on = "<island id>"`; the editor sets it when you drop
  something there, and can add a jump pad that leads up. The ground below stays usable.
- **Bridge** (`bridges`): a deck between islands or ground, with optional rails and sag.
- **Tunnel** (`tunnels`): two mouths and a route. It dives by itself until there are `cover` meters over the ceiling and
  never gets steeper than `max_slope`. The mouths open real holes in the terrain, in the 3D view and in the engines.

All three follow the symmetry of the editor. Every version with any of them has a `volumes.glb`, which the engine
packages include with collision.

Side panels:

- **Properties:** the selected item, or the map settings when nothing is selected. Map settings cover the terrain
  generator, relief and water, materials with swatches, lighting and teams.
- **Fill:** fill from a prompt, plus the scatter rules. Each rule has a density, spacing, regions to use or avoid,
  path distance, slope and items.
- **Assets:** sets one asset for every object of a kind, from this project or any other. Another project's asset is
  referenced as `project:slug`. It also generates the assets the map is still missing, in the project style.
- **Report:** the validators.
- **Layers:** show/hide and lock layers.

### 3D editing

The **2D / 3D** switch in the tool bar (key 3) edits the same document in the 3D scene, with the same history, symmetry
and snapping. Select, Object, Island, Bridge, Tunnel, Sculpt and Paint work in 3D; the other tools are 2D only.

- **Select/move:** click an object to select it and drag it over the ground. The green cone lifts it, the yellow arrow or R
  turns it, Ctrl+D duplicates it and Del removes it.
- **Object:** a ghost of the kind follows the cursor; click to place.
- **Sculpt / Paint:** a brush ring follows the terrain. The stroke is applied at once in the view (heights and splat
  weights on the client) and committed to the document on release, then the server result replaces the preview.
  Ctrl swaps raise and lower, Shift smooths, flatten levels to the height under the first point, `[` and `]` resize
  the brush.
- **Camera:** in brush tools the left button edits and the right button orbits; otherwise left orbits and right pans.

### 3D scene, walk and fly

The asset page (**3D terrain**) and the 3D editor share one scene:

- **Terrain:** heights from `POST /api/projects/{slug}/map/heights.bin` (float32 meters, `X-Rows`/`X-Cols`, plus
  `X-Water` when the map has water) and a splat material from `POST /api/projects/{slug}/map/surface`: up to 12
  materials blended by the splat weights, each an albedo and a normal map in texture arrays, repeated every `tiling`
  meters, with a second rotated sample that hides the repetition. Textures come from
  `GET /api/projects/{slug}/map/material.png` (procedural, or the material's texture asset; a `normal.png` next to the
  asset's image is used as its normal map).
- **Objects:** an object or scatter instance whose asset is a 3D model is drawn with that model (instanced, base on the
  ground, the model's size in meters times the instance scale). Kinds without a model get stand-ins built from a few
  parts (team-colored roofs, glowing lamps and crystals, layered tree crowns).
- **Levels of detail:** models of 800 faces or more get two lighter copies (30% and 10% of the faces, at most 3000 and
  900, with 512 and 256 px textures baked from the original), used while the model takes less than 30% and 10% of the
  view height. `POST /api/projects/{slug}/map/resolve` lists them in `lod_urls`; the first time it starts making them in
  the background and answers `lods_pending`, and the model shows as a stand-in until they are ready. They are cached in
  `.forge/lods/` of the project that owns the model; the asset is not changed. A model that cannot be reduced is drawn
  in full (`*.failed` in the cache holds the reason; delete it to try again).
- **Shadows** are drawn again only when an object, the terrain or the sun changes.
- **Light:** the look's sun, tint (softened) and ambient, plus an environment map so metallic models have something to
  reflect. **Daylight** switches to a neutral light to edit dark maps; it only changes the view.
- **Cameras:** Orbit, Top view and **Walk / fly**. Walk/fly is first person with the pointer locked: the mouse looks,
  WASD or the arrows move, Shift runs, Space jumps (walk) or rises (fly), C descends, F switches walk and fly, the wheel
  changes the speed and Esc leaves. Walking follows the ground with gravity, stops at slopes over about 42° and slides
  around blocking objects; flying never goes under the ground, except past the edge of a map with a
  shape or a body.

- **Hero:** a high camera over a hero that walks where you click, by the shortest way over ramps, bridges, tunnels and
  jump pads. The bar shows how long each team takes to get there at the chosen speed; **vision** lights up what the
  hero can see past trees, walls and ridges. Q/E turn the camera, 1/2 go to the bases, S stops.
- **Arrival times** paints the ground with the team that gets there first; white is where both arrive together.

## Assets in a map

An object or scatter item has a `kind`, such as tower, tree or lamp. It can also have an `asset` reference: `slug`,
`slug@v002`, or `other-project:slug`. 3D models become model instances in the engines, and images become
sprites/billboards. Without an asset, exports use a placeholder shape sized from the kind (box, cylinder, cone or
sphere), so the map can be play-tested before any art exists.

**Model kits** give every kind a model from the start. The starter kit (113 low-poly models built by the tool, in meters,
CC0) is always there and has snow, dark and arid versions. **Setup > Map models** downloads the KayKit packs, also
CC0, from their GitHub repositories at a pinned commit. A kit lives in a library project of its own, and is applied by
the New map page, the Assets panel, `kit` in `map.generate` or the `map.kit` pipeline.

**Models of your own, as a set** (Assets panel): first a picture of each item in the map's style, then a 3D model of the
ones you keep. The second team's picture is an edit of the first one's, so both match. Each model is linked to the map
when it is ready.

**Texture variations:** `map.textures` with `variations` (1 to 6) makes several textures per material, puts the one that
shows the least repetition in use and keeps the others in the material's `variants`, to choose from in Properties.

**Generating missing assets** (`map_asset_plan`, the Assets panel) follows the flow that gave the best results in
earlier concept work:

- **Style first.** With a project style, prompts are written as `raw_prompt`: the style at the start, then the
  subject, the parts with concrete materials and colors, props with explicit counts, the camera and the light. The
  automatic style suffix diluted the look, so it is not used.
- **One master, then edits.** Team A's asset is the master. Team B's version is a `2d.edit` of the master that changes
  only the team accent color and keeps everything else identical. This makes both teams' towers match.
- **Explicit wording** avoids common failures: "a single …, exactly one object" and sizes for small props.
- **Creator Soul.** When the project has a soul attached, props are generated with `2d.soul` instead.
- **Target:** auto (3D structures, 2D props), 2D top-down sprites, or 3D models (`3d.text_to_3d`).

## Engine exports

Every export is a folder with a README describing the import steps.

**Godot 4 (`map.godot`)**
- `<name>.tscn` contains the terrain mesh (glTF), the water plane, lights, and one node per object and scatter instance.
  Each instance is either the asset's glTF or a placeholder mesh.
- Also included: `heightmap.r16` plus `map_info.json` for Terrain3D, the splat maps and `placements.json`.
- Copy the folder into the project and open the scene.
- Navigation: a `NavigationRegion3D` with a NavigationMesh (agent radius and max slope set) that parses the
  `navigation_source` group (terrain and object layers, not the water). Blocking objects get a StaticBody3D with a
  box or cylinder shape sized from their kind. Bake it once in the editor (**Bake NavigationMesh**).
- Coordinates: X = x, Y = height, Z = y. Yaw = −rotation.

**Unity (`map.unity`)**
- `heightmap.raw` is 16-bit little-endian at 2^n+1 resolution. It comes with splat control maps, `<name>.mapdata.json`
  (placements) and an editor script under `Editor/`.
- To import, copy the folder under `Assets/` and run **Tools → Asset Forge → Import <name>**. The script creates a
  Terrain with layers and instantiates the prefabs and models.
- The models need no other package: each `.glb` comes with a `.mesh.json` the script builds meshes and materials from.
  With glTFast or UnityGLTF installed, the `.glb` files are used instead.
- Navigation: blocking objects get a carving NavMeshObstacle. With the AI Navigation package
  (`com.unity.ai.navigation`) the script adds a NavMeshSurface to the root and bakes it; the package is reached by
  reflection, so the script compiles without it.
- Coordinates: Z = height − y. Yaw offset is 180° for glTFast.

**Unreal Engine 5 (`map.unreal`)**
- One step: in the editor, **Tools → Execute Python Script** → `import_map.py`. It builds and saves the level
  `/Game/AssetForgeMaps/<name>/<name>`. Without opening the editor: `forge map unreal <folder> --project <.uproject>`
  finds the engine (`FORGE_UNREAL_EDITOR`, or the Epic launcher's list), or run
  `UnrealEditor-Cmd <.uproject> -ExecutePythonScript=<import_map.py> -unattended -RenderOffScreen`. Do not use
  `-run=pythonscript`: a commandlet runs no frames, so there is no navmesh.
- The level has:
  - the Landscape, with one painted layer per material, and holes at the mouths of tunnels
  - rivers, lakes, falls and sea that flow, with the map's own water materials (lava glows); islands, bridges and
    tunnels with collision
  - objects as actors, scatter as instances (one actor per model), models or placeholders in their colors
  - PlayerStarts, trigger boxes and TargetPoints; every actor has tags with the map's data (`kind=`, `team=`, `id=`,
    `target_cm=`)
  - sun, sky and exposure; a NavMeshBoundsVolume, blocked water and the navmesh, already built
- A map with an outline keeps the painted Landscape: what is outside is hidden (no collision there either), and a strip of
  ground follows the exact outline, with the walls and the bottom of the body, all solid. A player who falls off is lost
  30 m under the lowest ground (`KillZ`).
- Importing again replaces what the script made (tag `AssetForge`) and keeps your own actors.
- Unreal 5.9 or newer. Older versions cannot make a Landscape from a script: they get the terrain as a mesh (`terrain.glb`,
  coarser: up to about 1 m off on steep river banks), and the README has the values to import `heightmap.png` and `weightmaps/` by hand.
- `target`: `vr` (automatic for the VR templates) has a coarser terrain, 1024 px textures, one texture sample per layer,
  a painted sky (the mobile renderer leaves the Sky Atmosphere black), 8 lamp lights at most, shorter draw distances and
  PlayerStarts on the floor. The README lists the project settings for a headset.
- Units are centimeters: X = x, Y = y, Z = height; yaw = rotation. Z scale = range in cm / 512.
- `<name>.mapdata.json` has everything the script reads; options are at the top of `import_map.py`.

The Godot, Unity and Unreal packages also ship `nav.png`; `include_nav = false` leaves the navigation out.

**Tiled (`map.tiled`)** is a `.tmj` file with an image layer (the render) and object layers for regions, paths, scatter
and objects, with their properties. When the map has a tile layer, each used terrain also becomes a tile layer with its
tileset image (`tilesets/terrain_N.png`) and a corner Wang set, so Tiled's terrain brush can keep editing it; the map's
tile size is then the cell size.

**Textures.** Every version writes `splat_<i>.png` (RGBA, 4 materials per page, weights summing to 255) and, for each
material, `materials/<id>.png` and `materials/<id>_n.png` (OpenGL normal map), at most 2048 px. The engine packages
write their textures at `texture_size` (default 2048; Unreal gets DirectX normal maps) and the version's
`terrain.glb` bakes a 2048 albedo. Good material textures come from `2d.seamless` (a seamless 2048 texture) followed by
`2d.material` (normal, height, AO and roughness); point the material's `texture` at the `-material` asset.

The asset page also has a **3D view**; see [3D scene, walk and fly](#3d-scene-walk-and-fly).

**Top-down picture (`map.topdown`)** renders a large PNG, with or without labels and objects.

**Levels of detail (`include_lods`, on by default):** Unity gets the `_lod1`/`_lod2` files and a LODGroup per model;
the Unreal script asks the engine to reduce each imported mesh; Godot makes its own levels on import.

The Godot scene was checked for structure. The Unity script was compiled with Unity's C# compiler against the Unity
6 editor assemblies. The Unreal import was run in Unreal 5.9, where a script compares the level with the map (positions,
sizes, collision, ground heights, open tunnels, materials, spawns, navmesh):

```
FORGE_UNREAL_TEST=1 pytest packages/forge_map/tests/test_unreal_engine.py
```

It takes a few minutes and is skipped by default.

## Validators

Generic checks:

- every object is inside the map
- no structure stands in water
- blocking objects do not overlap
- asset references resolve; objects without an asset are listed
- lanes, roads and trails are clear of blocking objects
- `nav.lanes`: both ends of every lane are in the same walkable component of the navigation layer

Genre checks for MOBA maps:

- two teams, each with one core inside its base
- per team and lane, at least two towers and one inhibitor
- every lane links both bases and is walkable end to end
- neutral objectives, an even number of jungle camps, and artifacts
- the layout is point-symmetric (a warning when it is not)

The report is saved with each version and shown in the UI and to agents.

## Navigation

`nav.py` computes a walkable mask on the build grid for an agent radius (0.5 m) and a max slope (35°). A cell is
blocked by water, by a blocking object (the kind's `blocks` flag, footprint radius times scale, inflated by the agent
radius; scatter instances included), by a slope steeper than the limit, or by a wall or fence path (its width plus the
agent radius). `components()` labels the connected walkable regions (4-neighborhood).

Each version writes `nav.png` (green walkable, red blocked, blue water, semi-transparent, the size of `topdown.png`)
and `extra.map.nav = {walkable_ratio, components}`. The viewer's **Navigation** toggle draws it over the top-down render.
Engines bake their own navmeshes from the exported geometry; `nav.png` is the engine-neutral preview and a ready 2D
collision map.

## Research: what other tools do and what was adopted

Sources surveyed:

- the AI map generators Summer Engine, SpriteFlow, StarryAI, GameLab Studio and Flixier
- the editors Tiled, LDtk, Dungeondraft and Inkarnate
- procedural tools: Wave Function Collapse, World Machine/Gaea, Houdini and the Unreal PCG framework
- the Unreal, Unity and Godot (TSCN, Terrain3D) import documentation

Most AI generators output a single image with no structure, which a game cannot use. The editors keep structure:
layers, typed objects, auto-tiling and paths. The procedural tools add rule-based scatter and heightmaps.

Adopted in v1:

- One layered, editable map document: terrain, materials, paths, regions, objects, scatter, layers and teams (Tiled, LDtk).
- Templates with parameter sliders: 7 layouts × 4 themes, plus size, seed, lanes and density (SpriteFlow).
- Prompt → fill: scatter rules, materials and lighting from a short prompt, in English or Portuguese, with an optional
  local-LLM rewrite (Summer Engine, SpriteFlow).
- Typed object placement with properties and teams (Tiled, LDtk entities).
- Heightmap terrain with generators, erosion and sculpting, exported as 16-bit heightmaps (World Machine/Gaea, engines).
- Rule-based Poisson scatter with density, spacing, region include/exclude, path distance, slope and height filters
  (Houdini, PCG).
- Path tool for lanes, roads, rivers, walls and fences. Paths flatten or carve the terrain and paint their material
  (GameLab, Dungeondraft).
- Splat/weight maps per material, painted or rule-based (Unity, Unreal, Gaea).
- Seamless material textures generated in the project style (`map.textures`).
- Versions, seeds and symmetric editing for competitive maps.
- Exporters for Godot, Unity and Unreal, plus Tiled interop.
- Validators, including the genre rules for MOBA maps.

Deferred (candidates for later):

- tile maps with Wang/corner auto-tiling and LDtk-style auto-layer rules
- painted collision/navigation layers
- region inpainting of the rendered map image with ComfyUI
- isometric and side-view modes
- WFC dungeon/module generation
- node-graph terrain
- level growth in chained segments
- LDtk JSON export
