"""Unity package: 16-bit RAW heightmap (2^n+1, little-endian), splat maps, terrain layer textures, placements and an
editor script that builds a Terrain (heights, layers, alphamaps), a water plane, the assets (through glTFast or UnityGLTF
when installed, otherwise from the plain mesh data written next to each .glb), colored placeholders and lights, NavMeshObstacles on blocking objects and a NavMeshSurface (when the AI
Navigation package is installed). Menu: Tools > Asset Forge > Import <map>.

Frame: Unity is Y-up and left-handed: X = map x, Z = map height minus map y (so the map is not mirrored), Y = height.
A clockwise yaw seen from above is a positive rotation around +Y.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from ..body import GROUND
from ..earth_cut import CUT
from ..build import Built
from ..lods import LOD_CULL, SCREEN_HEIGHTS
from ..mesh import albedo
from .common import (NAV_AGENT_RADIUS, NAV_MAX_SLOPE, collect_placements, dump, height16, holes_at, new_package, summary,
                     volumes_for, weights_at, write_common, write_lods, write_nav, write_textures)


def resolution_for(n: int) -> int:
    """Smallest valid Unity heightmap resolution (2^k + 1, 33..4097) that holds n samples."""
    r = 33
    while r < n and r < 4097:
        r = (r - 1) * 2 + 1
    return r


def _volumes(b: Built, res: int) -> list[dict]:
    """The edge and the body of a shaped map, islands, bridges and tunnels as plain mesh data: Unity reads them without a glTF importer. Mirroring the map's y
    into Unity's z turns the triangles around."""
    H = b.doc.size[1]
    flat = lambda a, n: [round(float(v), n) for v in a.ravel()]  # noqa: E731
    out = []
    for v in volumes_for(b, res):
        for i, p in enumerate(v.parts):
            pos, nor, uv = p.vertices.copy(), p.normals.copy(), p.uv
            if p.material in (GROUND, CUT):         # Unity reads a picture from its bottom row
                uv = np.stack([uv[:, 0], 1 - uv[:, 1]], 1)
            pos[:, 2], nor[:, 2] = H - pos[:, 2], -nor[:, 2]
            out.append({"id": f"{v.id}_{p.role}{i}", "name": v.name, "kind": v.kind, "layer": v.layer,
                        "material": p.material or "", "color": p.color, "positions": flat(pos, 3),
                        "normals": flat(nor, 3), "uvs": flat(uv, 5 if p.material == GROUND else 4),
                        "indices": [int(k) for k in p.faces[:, ::-1].ravel()]})
    return out


def _waters(pkg) -> list[dict]:
    """Rivers, waterfalls and lakes as plain mesh data, with the textures they use written next to the terrain's."""
    from ..surface import material_maps
    from ..water import looks

    b, H = pkg.built, pkg.built.doc.size[1]
    mats, files, out = looks(b.doc), {}, []
    flat = lambda a, n: [round(float(v), n) for v in a.ravel()]  # noqa: E731
    for w in b.water_bodies():
        for i, p in enumerate(w.parts):
            m = mats[p.material]
            if m.id not in files:
                mm = material_maps(m, b.resolver.file, max_side=1024, seed=b.doc.seed)
                stem = "textures/water_" + "".join(ch if ch.isalnum() else "_" for ch in m.id.strip("_"))
                pkg.add_image(stem + ".png", mm.albedo)
                pkg.add_image(stem + "_normal.png", mm.normal)
                files[m.id] = stem
            pos, nor, uv = p.vertices.copy(), p.normals.copy(), p.uv.copy()
            pos[:, 2], nor[:, 2] = H - pos[:, 2], -nor[:, 2]
            speed = (w.flow if p.role == "water" else max(3.0, w.flow * 4)) / m.tiling
            out.append({"id": f"{w.id}_{p.role}{i}", "name": w.name, "kind": p.role, "layer": w.layer,
                        "material": files[m.id], "color": p.color, "positions": flat(pos, 3), "normals": flat(nor, 3),
                        "uvs": flat(uv, 4), "indices": [int(k) for k in p.faces[:, ::-1].ravel()],
                        "opacity": w.opacity, "speed": round(speed, 4), "smoothness": round(1 - m.roughness, 3)})
    return out


def _write_plain_models(pkg) -> None:
    """`<model>.glb.mesh.json` and its textures: Unity reads no glTF by itself, so the importer builds the models from
    this when no glTF package is installed. Turned the way glTFast turns them (x mirrored)."""
    import trimesh

    b64 = lambda a, t: base64.b64encode(np.ascontiguousarray(a, dtype=t).tobytes()).decode("ascii")  # noqa: E731
    seen: dict[str, str] = {}

    def texture(im) -> str:
        if im is None:
            return ""
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        if max(im.size) > 2048:
            im.thumbnail((2048, 2048))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        key = hashlib.sha1(buf.getvalue()).hexdigest()[:16]
        if key not in seen:
            seen[key] = f"assets/tex_{key}.png"
            pkg.add(seen[key], buf.getvalue())
        return seen[key]

    for rel in sorted({str(f.relative_to(pkg.root).as_posix()) for f in pkg.files if f.suffix == ".glb"}):
        if not rel.startswith("assets/"):
            continue
        parts = []
        for m in trimesh.load(pkg.root / rel, force="scene").dump(concatenate=False):
            if not isinstance(m, trimesh.Trimesh) or not len(m.faces):
                continue
            pos, nor = np.array(m.vertices), np.array(m.vertex_normals)
            pos[:, 0], nor[:, 0] = -pos[:, 0], -nor[:, 0]
            uv = getattr(m.visual, "uv", None)
            mat = getattr(m.visual, "material", None)
            pbr = mat.to_pbr() if hasattr(mat, "to_pbr") else mat
            base = getattr(pbr, "baseColorFactor", None)
            base = [255, 255, 255, 255] if base is None else [float(c) * (255 if max(base) <= 1 and max(base) > 0 and isinstance(base[0], float) else 1) for c in base]
            colors = m.visual.vertex_colors if m.visual.kind == "vertex" else None
            parts.append({"positions": b64(pos, "<f4"), "normals": b64(nor, "<f4"),
                          "uvs": b64(uv, "<f4") if uv is not None and len(uv) == len(pos) else "",
                          "colors": b64(colors, "u1") if colors is not None else "",
                          "indices": b64(m.faces[:, ::-1], "<i4"),
                          "albedo": texture(getattr(pbr, "baseColorTexture", None)),
                          "normal": texture(getattr(pbr, "normalTexture", None)),
                          "color": "#" + "".join(f"{int(max(0, min(255, c))):02x}" for c in base[:3]),
                          "roughness": round(float(r), 3) if (r := getattr(pbr, "roughnessFactor", None)) is not None else 0.8})
        if parts:
            pkg.add(rel + ".mesh.json", json.dumps({"parts": parts}))


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_nav: bool = True, texture_size: int = 2048, include_lods: bool = True) -> list[Path]:
    pkg = new_package(b, out_dir, "unity")
    write_common(pkg, topdown)
    collect_placements(pkg, include_scatter)
    if include_lods:
        write_lods(pkg)
    _write_plain_models(pkg)
    textures = write_textures(pkg, "opengl", texture_size)
    res = resolution_for(max(b.grid.shape))
    volumes = _volumes(b, res)
    if any(v["material"] == GROUND for v in volumes):
        pkg.add_image("textures/ground.png", albedo(b, texture_size))
    waters = _waters(pkg)
    if waters:
        pkg.add(f"{pkg.name}.water.json", json.dumps({"volumes": waters}))
        pkg.add("AssetForgeWaterFlow.cs", FLOW_CS)
    if volumes:
        pkg.add(f"{pkg.name}.volumes.json", json.dumps({"volumes": volumes}))
    W, H = b.doc.size
    h16, top = height16(b, res, res)
    # Unity rows go from z = 0 (the map's bottom edge) upward: flip the map's rows
    pkg.add("heightmap.raw", np.flipud(h16).astype("<u2").tobytes())
    holes = holes_at(b, res - 1)
    if holes is not None:
        pkg.add("holes.raw", np.flipud(holes).astype(np.uint8).tobytes())
    ar = max(32, res - 1)
    w = weights_at(b, ar, ar)
    splats = []
    for i in range(0, len(w), 4):
        chunk = np.zeros((4, ar, ar), np.float32)
        chunk[: len(w[i:i + 4])] = w[i:i + 4]
        # PNG row 0 is the top of the map; Unity's GetPixel(x, 0) is the bottom row = z 0: no flip needed
        im = Image.fromarray((np.moveaxis(chunk, 0, -1) * 255 + 0.5).astype(np.uint8), "RGBA")
        rel = f"splat_{i // 4}.png"
        pkg.add_image(rel, im)
        splats.append(rel)
    nav = write_nav(pkg, topdown.size if topdown is not None else None) if include_nav else None
    placements = []
    for p in pkg.placements:
        d = p.to_dict()
        d.update(ux=round(p.x, 3), uy=round(p.h, 3), uz=round(H - p.y, 3))
        placements.append(d)
    data = {"name": pkg.name, "size_x": W, "size_z": H, "height": round(top, 4), "heightmap": "heightmap.raw",
            "heightmap_resolution": res, "alphamap_resolution": ar, "splats": splats,
            "layers": [{"id": mid, **t} for mid, t in textures.items() if mid != CUT],
            "has_water": pkg.water_height is not None, "water_height": round(pkg.water_height or 0.0, 3),
            "water_color": b.doc.look.water_color, "holes": "holes.raw" if holes is not None else "",
            "has_volumes": bool(volumes), "has_rivers": bool(waters), "include_nav": include_nav, "lod_heights": [*SCREEN_HEIGHTS, LOD_CULL],
            "nav_agent_radius": NAV_AGENT_RADIUS, "nav_max_slope": NAV_MAX_SLOPE, "placements": placements}
    pkg.add(f"{pkg.name}.mapdata.json", dump(data))
    cls = "AssetForgeMap_" + "".join(ch for ch in pkg.name if ch.isalnum())
    pkg.add(f"Editor/{cls}.cs", CSHARP.replace("__CLASS__", cls).replace("__NAME__", pkg.name))
    pkg.add("map_info.json", dump({**summary(pkg), "engine": "unity", "heightmap_resolution": res,
                                   "byte_order": "little-endian (Windows)", "height_m": round(top, 3), "navigation": nav}))
    pkg.add("README.md", README.format(name=pkg.name, w=W, h=H, res=res, top=round(top, 2), cls=cls)
            + (README_NAV.format(radius=NAV_AGENT_RADIUS, slope=NAV_MAX_SLOPE) if include_nav else ""))
    return pkg.files


README = """# {name} — Unity

1. Copy this folder into `Assets/` of a Unity project (2021.3 or newer). The 3D models come in without any
   other package (from the `.mesh.json` next to each one). With **glTFast** (`com.unity.cloud.gltfast`) or UnityGLTF
   installed the `.glb` files are used instead, with their full materials.
2. Menu **Tools > Asset Forge > Import {name}**. It creates `Terrain/` (TerrainData, TerrainLayers, materials) and a
   `{name}` GameObject with the terrain, the water plane and every object grouped by layer.

Models with `_lod1` and `_lod2` files get a **LODGroup** that swaps to them when the object is small on screen.

Floating islands, bridges and tunnels come from `{name}.volumes.json` as meshes with a MeshCollider (saved in
`Terrain/`), and the tunnel mouths are cut in the terrain with its holes. A map that is not square keeps a square
Unity Terrain with holes outside its outline; the same file has the strip of ground that follows the outline, the walls
and the bottom of the map. `volumes.glb` has the same meshes for other
tools.

Manual import: `heightmap.raw` is {res}×{res}, 16-bit, little-endian (Byte Order: Windows), no vertical flip,
terrain size {w} × {top} × {h} m. `splat_N.png` hold the layer weights (RGBA = four layers each).

Yaw: the importer adds `YawOffset` (180°, right for glTFast) to every object. Use 0 with UnityGLTF if models face
backwards. The editor script is `Editor/{cls}.cs`.
"""

README_NAV = """
## Navigation

Blocking objects get a carving **NavMeshObstacle** sized from their kind. With the **AI Navigation** package
(`com.unity.ai.navigation`) installed, the importer also adds a **NavMeshSurface** to the map root (collecting the
physics colliders of its children: the terrain and the placeholders) and bakes it. Without the package the script
still compiles and only logs a hint; install it and run the import again, or add the surface by hand.

The map was checked for agents of {radius} m radius and slopes up to {slope}°: set the same values on the agent type
(Window > AI > Navigation) before baking. Water is not excluded by the bake: mark it with a NavMeshModifierVolume
(Not Walkable) if agents must not wade. `nav.png` is the walkable preview Asset Forge computed (green walkable, red
blocked, blue water; row 0 = map top), useful as a 2D collision map.
"""

FLOW_CS = """using UnityEngine;

/// Scrolls the texture of a river or waterfall along its flow (speed: texture repeats per second).
public class AssetForgeWaterFlow : MonoBehaviour
{
    public float speed = 0.1f;
    Renderer body;
    MaterialPropertyBlock block;
    static readonly int BaseMap = Shader.PropertyToID("_BaseMap_ST");
    static readonly int MainTex = Shader.PropertyToID("_MainTex_ST");

    void Awake() { body = GetComponent<Renderer>(); block = new MaterialPropertyBlock(); }

    void Update()
    {
        var st = new Vector4(1f, 1f, 0f, -Mathf.Repeat(Time.time * speed, 1f));
        body.GetPropertyBlock(block);
        block.SetVector(BaseMap, st);
        block.SetVector(MainTex, st);
        body.SetPropertyBlock(block);
    }
}
"""

CSHARP = r"""// Generated by Asset Forge (map exporter). Builds the map "__NAME__" from the files next to this folder.
#if UNITY_EDITOR
#pragma warning disable 0649  // fields filled by JsonUtility
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class __CLASS__
{
    // glTFast imports glTF models facing +Z, which faces the map's top: turn them around. UnityGLTF: use 0.
    const float YawOffset = 180f;

    [System.Serializable] class Layer { public string id; public string albedo; public string normal; public float tiling; public float roughness; }
    [System.Serializable] class Placement
    {
        public string id; public string name; public string kind; public string layer; public string team; public string color;
        public string asset; public string asset_kind; public string shape; public string[] lods;
        public float ux; public float uy; public float uz; public float yaw; public float scale; public float width; public float height;
        public bool light; public bool blocks;
    }
    [System.Serializable] class MapData
    {
        public string name; public float size_x; public float size_z; public float height;
        public string heightmap; public int heightmap_resolution; public int alphamap_resolution;
        public string[] splats; public Layer[] layers; public bool has_water; public float water_height; public string water_color;
        public string holes; public bool has_volumes; public bool has_rivers; public bool include_nav; public float nav_agent_radius; public float nav_max_slope; public float[] lod_heights;
        public Placement[] placements;
    }

    [System.Serializable] class VolumeMesh
    {
        public string id; public string name; public string kind; public string layer; public string material; public string color;
        public float[] positions; public float[] normals; public float[] uvs; public int[] indices;
        public float opacity; public float speed; public float smoothness;
    }
    [System.Serializable] class ModelPart
    {
        // base64 of little-endian numbers: floats, bytes (colors) and ints (indices)
        public string positions; public string normals; public string uvs; public string colors; public string indices;
        public string albedo; public string normal; public string color; public float roughness;
    }
    [System.Serializable] class ModelData { public ModelPart[] parts; }
    [System.Serializable] class VolumeData { public VolumeMesh[] volumes; }

    [MenuItem("Tools/Asset Forge/Import __NAME__")]
    public static void Import()
    {
        var guids = AssetDatabase.FindAssets("__NAME__.mapdata");
        if (guids.Length == 0) { Debug.LogError("Asset Forge: __NAME__.mapdata.json not found in the project"); return; }
        string dataPath = AssetDatabase.GUIDToAssetPath(guids[0]);
        string dir = Path.GetDirectoryName(dataPath).Replace('\\', '/');
        var map = JsonUtility.FromJson<MapData>(File.ReadAllText(dataPath));
        string outDir = dir + "/Terrain";
        if (!AssetDatabase.IsValidFolder(outDir)) AssetDatabase.CreateFolder(dir, "Terrain");

        // heights
        int n = map.heightmap_resolution;
        var raw = File.ReadAllBytes(dir + "/" + map.heightmap);
        var heights = new float[n, n];
        for (int z = 0; z < n; z++)
            for (int x = 0; x < n; x++)
            {
                int i = (z * n + x) * 2;
                heights[z, x] = (raw[i] | (raw[i + 1] << 8)) / 65535f;
            }
        var td = new TerrainData();
        td.heightmapResolution = n;
        td.size = new Vector3(map.size_x, Mathf.Max(map.height, 0.01f), map.size_z);
        td.SetHeights(0, 0, heights);
        if (!string.IsNullOrEmpty(map.holes))
        {
            // the mouths of the tunnels: true = ground, false = hole
            var hraw = File.ReadAllBytes(dir + "/" + map.holes);
            int hn = td.holesResolution;
            if (hraw.Length == hn * hn)
            {
                var solid = new bool[hn, hn];
                for (int z = 0; z < hn; z++)
                    for (int x = 0; x < hn; x++) solid[z, x] = hraw[z * hn + x] == 0;
                td.SetHoles(0, 0, solid);
            }
            else Debug.LogWarning("Asset Forge: holes.raw does not fit the terrain, the tunnel mouths stay closed");
        }

        // layers
        var layers = new List<TerrainLayer>();
        foreach (var l in map.layers)
        {
            MarkNormal(dir + "/" + l.normal);
            var tl = new TerrainLayer();
            tl.diffuseTexture = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + l.albedo);
            tl.normalMapTexture = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + l.normal);
            tl.tileSize = new Vector2(l.tiling, l.tiling);
            tl.smoothness = 1f - l.roughness;
            AssetDatabase.CreateAsset(tl, outDir + "/" + l.id + ".terrainlayer");
            layers.Add(tl);
        }
        td.terrainLayers = layers.ToArray();
        int ar = map.alphamap_resolution;
        td.alphamapResolution = ar;
        if (layers.Count > 0)
        {
            var alpha = new float[ar, ar, layers.Count];
            for (int s = 0; s < map.splats.Length; s++)
            {
                var tex = new Texture2D(2, 2);
                tex.LoadImage(File.ReadAllBytes(dir + "/" + map.splats[s]));
                for (int y = 0; y < ar; y++)
                    for (int x = 0; x < ar; x++)
                    {
                        Color c = tex.GetPixel(x * tex.width / ar, y * tex.height / ar);
                        for (int ch = 0; ch < 4; ch++)
                        {
                            int li = s * 4 + ch;
                            if (li < layers.Count) alpha[y, x, li] = c[ch];
                        }
                    }
                Object.DestroyImmediate(tex);
            }
            for (int y = 0; y < ar; y++)
                for (int x = 0; x < ar; x++)
                {
                    float sum = 0;
                    for (int li = 0; li < layers.Count; li++) sum += alpha[y, x, li];
                    if (sum <= 0) { alpha[y, x, 0] = 1; continue; }
                    for (int li = 0; li < layers.Count; li++) alpha[y, x, li] /= sum;
                }
            td.SetAlphamaps(0, 0, alpha);
        }
        AssetDatabase.CreateAsset(td, outDir + "/" + map.name + "_TerrainData.asset");

        var root = new GameObject(map.name);
        var terrainGo = Terrain.CreateTerrainGameObject(td);
        terrainGo.name = "Terrain";
        terrainGo.transform.SetParent(root.transform, false);

        if (map.has_water)
        {
            var water = GameObject.CreatePrimitive(PrimitiveType.Plane);
            water.name = "Water";
            water.transform.SetParent(root.transform, false);
            water.transform.position = new Vector3(map.size_x / 2f, map.water_height, map.size_z / 2f);
            water.transform.localScale = new Vector3(map.size_x / 10f, 1f, map.size_z / 10f);
            Object.DestroyImmediate(water.GetComponent<Collider>());
            water.GetComponent<Renderer>().sharedMaterial = MaterialFor(outDir, map.water_color, 0.8f);
        }

        var groups = new Dictionary<string, Transform>();
        if (map.has_rivers) BuildRivers(root.transform, map, dir, outDir);
        if (map.has_volumes) BuildVolumes(root.transform, groups, map, dir, outDir);
        foreach (var p in map.placements)
        {
            if (!groups.TryGetValue(p.layer ?? "objects", out var group))
            {
                var g = new GameObject(string.IsNullOrEmpty(p.layer) ? "objects" : p.layer);
                g.transform.SetParent(root.transform, false);
                group = groups[p.layer ?? "objects"] = g.transform;
            }
            GameObject go = null;
            float lift = 0f;
            if (p.asset_kind == "mesh" && !string.IsNullOrEmpty(p.asset))
            {
                var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(dir + "/" + p.asset);
                go = WithLods(prefab != null ? (GameObject)PrefabUtility.InstantiatePrefab(prefab) : PlainModel(dir, p.asset, outDir), p, map, dir, outDir);
                if (go != null && p.blocks) AddCollider(go, p);
            }
            if (go == null)
            {
                var prim = p.shape == "box" ? PrimitiveType.Cube : p.shape == "sphere" ? PrimitiveType.Sphere : PrimitiveType.Cylinder;
                go = GameObject.CreatePrimitive(prim);
                float h = Mathf.Max(p.height, 0.1f), w = Mathf.Max(p.width, 0.1f);
                go.transform.localScale = new Vector3(w, prim == PrimitiveType.Cylinder ? h / 2f : h, w);
                go.GetComponent<Renderer>().sharedMaterial = MaterialFor(outDir, p.color, 1f);
                lift = h / 2f * p.scale;
            }
            go.name = p.name;
            go.transform.SetParent(group, false);
            go.transform.position = new Vector3(p.ux, p.uy + lift, p.uz);
            go.transform.rotation = Quaternion.Euler(0f, p.yaw + YawOffset, 0f);
            go.transform.localScale = go.transform.localScale * p.scale;
            if (map.include_nav && p.blocks) AddObstacle(go, p, lift > 0f);
            if (p.light)
            {
                var lgo = new GameObject("Light");
                lgo.transform.SetParent(go.transform, false);
                lgo.transform.position = new Vector3(p.ux, p.uy + p.height * p.scale, p.uz);
                var light = lgo.AddComponent<Light>();
                light.type = LightType.Point;
                light.range = 9f;
                light.intensity = 1.6f;
                light.color = p.kind == "lamp" ? new Color(1f, 0.77f, 0.43f) : new Color(1f, 0.48f, 0.16f);
            }
        }
        if (map.include_nav) BuildNavMesh(root);
        AssetDatabase.SaveAssets();
        Undo.RegisterCreatedObjectUndo(root, "Import Asset Forge map");
        Selection.activeObject = root;
        Debug.Log("Asset Forge: imported " + map.name + " (" + map.placements.Length + " objects)");
    }

    // Floating islands, bridges and tunnels: meshes from the volumes file, with the terrain layer textures.
    static void BuildVolumes(Transform root, Dictionary<string, Transform> groups, MapData map, string dir, string outDir)
    {
        var data = JsonUtility.FromJson<VolumeData>(File.ReadAllText(dir + "/" + map.name + ".volumes.json"));
        foreach (var v in data.volumes)
        {
            if (!groups.TryGetValue(v.layer, out var group))
            {
                var g = new GameObject(v.layer);
                g.transform.SetParent(root, false);
                group = groups[v.layer] = g.transform;
            }
            var mesh = MeshOf(v);
            AssetDatabase.CreateAsset(mesh, outDir + "/" + v.id + ".asset");
            var go = new GameObject(v.name + " (" + v.id + ")");
            go.transform.SetParent(group, false);
            go.isStatic = true;
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            go.AddComponent<MeshCollider>().sharedMesh = mesh;
            go.AddComponent<MeshRenderer>().sharedMaterial = LayerMaterial(outDir, dir, map, v);
        }
    }

    // Rivers, waterfalls and lakes: see-through meshes whose texture scrolls along the flow (no colliders).
    static void BuildRivers(Transform root, MapData map, string dir, string outDir)
    {
        var data = JsonUtility.FromJson<VolumeData>(File.ReadAllText(dir + "/" + map.name + ".water.json"));
        var group = new GameObject("Rivers and lakes").transform;
        group.SetParent(root, false);
        var flow = System.Type.GetType("AssetForgeWaterFlow, Assembly-CSharp");
        foreach (var v in data.volumes)
        {
            var mesh = MeshOf(v);
            AssetDatabase.CreateAsset(mesh, outDir + "/" + v.id + ".asset");
            var go = new GameObject(v.name + " (" + v.id + ")");
            go.transform.SetParent(group, false);
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            var r = go.AddComponent<MeshRenderer>();
            r.sharedMaterial = WaterMaterial(outDir, dir, v);
            r.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            if (flow != null && v.speed > 0f)
            {
                var c = new SerializedObject(go.AddComponent(flow));
                c.FindProperty("speed").floatValue = v.speed;
                c.ApplyModifiedPropertiesWithoutUndo();
            }
        }
    }

    static Mesh MeshOf(VolumeMesh v)
    {
        int n = v.positions.Length / 3;
        var pos = new Vector3[n]; var nor = new Vector3[n]; var uv = new Vector2[n];
        for (int i = 0; i < n; i++)
        {
            pos[i] = new Vector3(v.positions[i * 3], v.positions[i * 3 + 1], v.positions[i * 3 + 2]);
            nor[i] = new Vector3(v.normals[i * 3], v.normals[i * 3 + 1], v.normals[i * 3 + 2]);
            uv[i] = new Vector2(v.uvs[i * 2], v.uvs[i * 2 + 1]);
        }
        var mesh = new Mesh { name = v.id };
        if (n > 65535) mesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;
        mesh.vertices = pos; mesh.normals = nor; mesh.uv = uv; mesh.triangles = v.indices;
        mesh.RecalculateTangents();
        mesh.RecalculateBounds();
        return mesh;
    }

    static Material WaterMaterial(string outDir, string dir, VolumeMesh v)
    {
        string key = "river:" + v.material + v.opacity;
        if (materials.TryGetValue(key, out var m) && m != null) return m;
        m = new Material(LitShader());
        var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + v.material + ".png");
        var color = new Color(1f, 1f, 1f, v.opacity);
        m.mainTexture = albedo;
        m.color = color;
        if (m.HasProperty("_BaseMap")) m.SetTexture("_BaseMap", albedo);
        if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", color);
        if (m.HasProperty("_BumpMap"))
        {
            m.SetTexture("_BumpMap", AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + v.material + "_normal.png"));
            m.EnableKeyword("_NORMALMAP");
        }
        if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", v.smoothness);
        if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", v.smoothness);
        if (v.opacity < 1f)
        {
            // transparent, in URP ("_Surface") and in the built-in Standard shader ("_Mode")
            if (m.HasProperty("_Surface")) m.SetFloat("_Surface", 1f);
            if (m.HasProperty("_Mode")) m.SetFloat("_Mode", 3f);
            m.SetOverrideTag("RenderType", "Transparent");
            m.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
            m.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
            m.SetInt("_ZWrite", 0);
            m.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
            m.EnableKeyword("_ALPHABLEND_ON");
            m.renderQueue = (int)UnityEngine.Rendering.RenderQueue.Transparent;
        }
        AssetDatabase.CreateAsset(m, outDir + "/mat_" + v.material.Substring(v.material.LastIndexOf('/') + 1) + "_" + Mathf.RoundToInt(v.opacity * 100) + ".mat");
        materials[key] = m;
        return m;
    }

    // A material with the textures of a terrain layer (or a flat color when the part has none).
    static Material LayerMaterial(string outDir, string dir, MapData map, VolumeMesh v)
    {
        Layer layer = null;
        foreach (var l in map.layers) if (l.id == v.material) layer = l;
        // the strip of ground along the edge of a map that is not square has a picture of the whole ground
        if (v.material == "_ground") layer = new Layer { id = "_ground", albedo = "textures/ground.png", normal = "", roughness = 0.9f };
        // and its walls, a cut through the layers of earth
        if (v.material == "_earth_cut") MarkNormal(dir + "/textures/earth_cut_normal.png");
        if (v.material == "_earth_cut") layer = new Layer { id = "_earth_cut", albedo = "textures/earth_cut_albedo.png", normal = "textures/earth_cut_normal.png", roughness = 0.95f };
        if (layer == null) return MaterialFor(outDir, v.color, 1f);
        string key = "layer:" + layer.id;
        if (materials.TryGetValue(key, out var m) && m != null) return m;
        m = new Material(LitShader());
        var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + layer.albedo);
        m.mainTexture = albedo;
        if (m.HasProperty("_BaseMap")) m.SetTexture("_BaseMap", albedo);
        if (m.HasProperty("_BumpMap") && layer.normal != "")
        {
            m.SetTexture("_BumpMap", AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + layer.normal));
            m.EnableKeyword("_NORMALMAP");
        }
        if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", 1f - layer.roughness);
        if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", 1f - layer.roughness);
        AssetDatabase.CreateAsset(m, outDir + "/mat_" + layer.id + ".mat");
        materials[key] = m;
        return m;
    }

    // The model and its lighter copies under one object, with a LODGroup that swaps them by height on screen.
    static GameObject WithLods(GameObject full, Placement p, MapData map, string dir, string outDir)
    {
        if (full == null) return null;
        if (p.lods == null || p.lods.Length == 0 || map.lod_heights == null || map.lod_heights.Length <= p.lods.Length) return full;
        var parts = new List<GameObject> { full };
        foreach (var file in p.lods)
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(dir + "/" + file);
            var part = prefab != null ? (GameObject)PrefabUtility.InstantiatePrefab(prefab) : PlainModel(dir, file, outDir);
            if (part != null) parts.Add(part);
        }
        if (parts.Count == 1) return full;
        var root = new GameObject(full.name);
        var levels = new LOD[parts.Count];
        for (int i = 0; i < parts.Count; i++)
        {
            parts[i].transform.SetParent(root.transform, false);
            // each level is used down to its height; the last one down to the culling height
            float until = i == parts.Count - 1 ? map.lod_heights[map.lod_heights.Length - 1] : map.lod_heights[i];
            levels[i] = new LOD(until, parts[i].GetComponentsInChildren<Renderer>());
        }
        var group = root.AddComponent<LODGroup>();
        group.SetLODs(levels);
        group.RecalculateBounds();
        return root;
    }

    // A solid volume for blocking objects, sized from their kind (the model stands on its pivot).
    static void AddCollider(GameObject go, Placement p)
    {
        float w = Mathf.Max(p.width, 0.1f), h = Mathf.Max(p.height, 0.1f);
        if (p.shape == "box")
        {
            var box = go.AddComponent<BoxCollider>();
            box.center = new Vector3(0f, h / 2f, 0f);
            box.size = new Vector3(w, h, w);
            return;
        }
        var capsule = go.AddComponent<CapsuleCollider>();
        capsule.center = new Vector3(0f, h / 2f, 0f);
        capsule.radius = w / 2f;
        capsule.height = h;
    }

    static readonly Dictionary<string, KeyValuePair<Mesh, Material>[]> plain = new Dictionary<string, KeyValuePair<Mesh, Material>[]>();

    static float[] Floats(string b64)
    {
        var raw = System.Convert.FromBase64String(b64);
        var a = new float[raw.Length / 4];
        System.Buffer.BlockCopy(raw, 0, a, 0, a.Length * 4);
        return a;
    }

    static Vector3[] Vectors(string b64)
    {
        var f = Floats(b64);
        var a = new Vector3[f.Length / 3];
        for (int i = 0; i < a.Length; i++) a[i] = new Vector3(f[i * 3], f[i * 3 + 1], f[i * 3 + 2]);
        return a;
    }

    // The model from the plain mesh data next to its .glb: used when no glTF importer is installed.
    static GameObject PlainModel(string dir, string file, string outDir)
    {
        if (!plain.TryGetValue(dir + "/" + file, out var parts) || (parts.Length > 0 && parts[0].Key == null))
        {
            string path = dir + "/" + file + ".mesh.json";
            if (!File.Exists(path)) return null;
            var data = JsonUtility.FromJson<ModelData>(File.ReadAllText(path));
            string stem = Path.GetFileNameWithoutExtension(file);
            string folder = outDir + "/Models";
            if (!AssetDatabase.IsValidFolder(folder)) AssetDatabase.CreateFolder(outDir, "Models");
            parts = new KeyValuePair<Mesh, Material>[data.parts.Length];
            for (int k = 0; k < parts.Length; k++)
            {
                var d = data.parts[k];
                var pos = Vectors(d.positions);
                var mesh = new Mesh { name = stem + "_" + k };
                if (pos.Length > 65535) mesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;
                mesh.vertices = pos;
                mesh.normals = Vectors(d.normals);
                if (!string.IsNullOrEmpty(d.uvs))
                {
                    var f = Floats(d.uvs);
                    var uv = new Vector2[f.Length / 2];
                    for (int i = 0; i < uv.Length; i++) uv[i] = new Vector2(f[i * 2], f[i * 2 + 1]);
                    mesh.uv = uv;
                }
                if (!string.IsNullOrEmpty(d.colors))
                {
                    var c = System.Convert.FromBase64String(d.colors);
                    var colors = new Color32[c.Length / 4];
                    for (int i = 0; i < colors.Length; i++) colors[i] = new Color32(c[i * 4], c[i * 4 + 1], c[i * 4 + 2], c[i * 4 + 3]);
                    mesh.colors32 = colors;
                }
                var raw = System.Convert.FromBase64String(d.indices);
                var index = new int[raw.Length / 4];
                System.Buffer.BlockCopy(raw, 0, index, 0, raw.Length);
                mesh.triangles = index;
                if (!string.IsNullOrEmpty(d.uvs)) mesh.RecalculateTangents();
                mesh.RecalculateBounds();
                AssetDatabase.CreateAsset(mesh, folder + "/" + mesh.name + ".asset");
                parts[k] = new KeyValuePair<Mesh, Material>(mesh, ModelMaterial(dir, folder, d));
            }
            plain[dir + "/" + file] = parts;
        }
        var root = new GameObject(Path.GetFileNameWithoutExtension(file));
        for (int k = 0; k < parts.Length; k++)
        {
            var go = parts.Length == 1 ? root : new GameObject("part" + k);
            if (go != root) go.transform.SetParent(root.transform, false);
            go.AddComponent<MeshFilter>().sharedMesh = parts[k].Key;
            go.AddComponent<MeshRenderer>().sharedMaterial = parts[k].Value;
        }
        return root;
    }

    // Shared by every part with the same textures, so equal models can be drawn together.
    static Material ModelMaterial(string dir, string folder, ModelPart d)
    {
        string key = "model:" + dir + d.albedo + d.normal + d.color + d.roughness;
        if (materials.TryGetValue(key, out var m) && m != null) return m;
        m = new Material(LitShader()) { enableInstancing = true };
        ColorUtility.TryParseHtmlString(d.color, out var c);
        m.color = c;
        if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
        if (!string.IsNullOrEmpty(d.albedo))
        {
            var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + d.albedo);
            m.mainTexture = albedo;
            if (m.HasProperty("_BaseMap")) m.SetTexture("_BaseMap", albedo);
        }
        if (!string.IsNullOrEmpty(d.normal) && m.HasProperty("_BumpMap"))
        {
            MarkNormal(dir + "/" + d.normal);
            m.SetTexture("_BumpMap", AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + d.normal));
            m.EnableKeyword("_NORMALMAP");
        }
        if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", 1f - d.roughness);
        if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", 1f - d.roughness);
        AssetDatabase.CreateAsset(m, AssetDatabase.GenerateUniqueAssetPath(folder + "/model.mat"));
        materials[key] = m;
        return m;
    }

    // Carving obstacle sized from the kind (world size divided by the object's scale); placeholders are centered,
    // assets stand on their pivot.
    static void AddObstacle(GameObject go, Placement p, bool centered)
    {
        var obstacle = go.AddComponent<UnityEngine.AI.NavMeshObstacle>();
        Vector3 ls = go.transform.lossyScale;
        float sx = Mathf.Max(Mathf.Abs(ls.x), 1e-4f), sy = Mathf.Max(Mathf.Abs(ls.y), 1e-4f), sz = Mathf.Max(Mathf.Abs(ls.z), 1e-4f);
        float w = Mathf.Max(p.width, 0.1f) * p.scale, h = Mathf.Max(p.height, 0.1f) * p.scale;
        obstacle.shape = p.shape == "box" ? UnityEngine.AI.NavMeshObstacleShape.Box : UnityEngine.AI.NavMeshObstacleShape.Capsule;
        obstacle.center = centered ? Vector3.zero : new Vector3(0f, h / 2f / sy, 0f);
        if (p.shape == "box") obstacle.size = new Vector3(w / sx, h / sy, w / sz);
        else { obstacle.radius = w / 2f / Mathf.Max(sx, sz); obstacle.height = h / sy; }
        obstacle.carving = true;
    }

    // NavMeshSurface lives in the optional AI Navigation package (com.unity.ai.navigation): it is reached by
    // reflection, so this script compiles with or without the package.
    static void BuildNavMesh(GameObject root)
    {
        var surfaceType = System.Type.GetType("Unity.AI.Navigation.NavMeshSurface, Unity.AI.Navigation");
        if (surfaceType == null)
        {
            Debug.Log("Asset Forge: install the AI Navigation package (com.unity.ai.navigation) and import again to bake a NavMeshSurface. Blocking objects already carry NavMeshObstacles.");
            return;
        }
        var surface = root.AddComponent(surfaceType);
        var collect = surfaceType.GetProperty("collectObjects");
        if (collect != null && System.Enum.IsDefined(collect.PropertyType, "Children"))
            collect.SetValue(surface, System.Enum.Parse(collect.PropertyType, "Children"));
        var geometry = surfaceType.GetProperty("useGeometry");
        if (geometry != null) geometry.SetValue(surface, UnityEngine.AI.NavMeshCollectGeometry.PhysicsColliders);
        var build = surfaceType.GetMethod("BuildNavMesh", System.Type.EmptyTypes);
        if (build != null) build.Invoke(surface, null);
        Debug.Log("Asset Forge: NavMeshSurface baked on " + root.name);
    }

    static void MarkNormal(string path)
    {
        var ti = AssetImporter.GetAtPath(path) as TextureImporter;
        if (ti != null && ti.textureType != TextureImporterType.NormalMap)
        {
            ti.textureType = TextureImporterType.NormalMap;
            ti.SaveAndReimport();
        }
    }

    static Shader LitShader()
    {
        return Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("HDRP/Lit") ?? Shader.Find("Standard");
    }

    static readonly Dictionary<string, Material> materials = new Dictionary<string, Material>();

    static Material MaterialFor(string outDir, string hex, float alpha)
    {
        string key = hex + alpha;
        if (materials.TryGetValue(key, out var m) && m != null) return m;
        m = new Material(LitShader());
        ColorUtility.TryParseHtmlString(hex, out var c);
        c.a = alpha;
        m.color = c;
        if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
        AssetDatabase.CreateAsset(m, outDir + "/mat_" + hex.TrimStart('#') + (alpha < 1f ? "_water" : "") + ".mat");
        materials[key] = m;
        return m;
    }
}
#endif
"""
