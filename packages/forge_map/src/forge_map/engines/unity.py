"""Unity package: 16-bit RAW heightmap (2^n+1, little-endian), splat maps, terrain layer textures, placements and an
editor script that builds a Terrain (heights, layers, alphamaps), a water plane, the assets (glTF needs glTFast or
UnityGLTF), colored placeholders and lights, NavMeshObstacles on blocking objects and a NavMeshSurface (when the AI
Navigation package is installed). Menu: Tools > Asset Forge > Import <map>.

Frame: Unity is Y-up and left-handed: X = map x, Z = map height minus map y (so the map is not mirrored), Y = height.
A clockwise yaw seen from above is a positive rotation around +Y.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from ..build import Built
from ..lods import LOD_CULL, SCREEN_HEIGHTS
from .common import (NAV_AGENT_RADIUS, NAV_MAX_SLOPE, collect_placements, dump, height16, holes_at, new_package, summary,
                     weights_at, write_common, write_lods, write_nav, write_textures)


def resolution_for(n: int) -> int:
    """Smallest valid Unity heightmap resolution (2^k + 1, 33..4097) that holds n samples."""
    r = 33
    while r < n and r < 4097:
        r = (r - 1) * 2 + 1
    return r


def _volumes(b: Built) -> list[dict]:
    """Islands, bridges and tunnels as plain mesh data: Unity reads them without a glTF importer. Mirroring the map's y
    into Unity's z turns the triangles around."""
    H = b.doc.size[1]
    flat = lambda a, n: [round(float(v), n) for v in a.ravel()]  # noqa: E731
    out = []
    for v in b.volume_meshes():
        for i, p in enumerate(v.parts):
            pos, nor = p.vertices.copy(), p.normals.copy()
            pos[:, 2], nor[:, 2] = H - pos[:, 2], -nor[:, 2]
            out.append({"id": f"{v.id}_{p.role}{i}", "name": v.name, "kind": v.kind, "layer": v.layer,
                        "material": p.material or "", "color": p.color, "positions": flat(pos, 3),
                        "normals": flat(nor, 3), "uvs": flat(p.uv, 4),
                        "indices": [int(k) for k in p.faces[:, ::-1].ravel()]})
    return out


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_nav: bool = True, texture_size: int = 2048, include_lods: bool = True) -> list[Path]:
    pkg = new_package(b, out_dir, "unity")
    write_common(pkg, topdown)
    collect_placements(pkg, include_scatter)
    if include_lods:
        write_lods(pkg)
    textures = write_textures(pkg, "opengl", texture_size)
    volumes = _volumes(b)
    if volumes:
        pkg.add(f"{pkg.name}.volumes.json", json.dumps({"volumes": volumes}))
    W, H = b.doc.size
    res = resolution_for(max(b.grid.shape))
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
            "layers": [{"id": mid, **t} for mid, t in textures.items()],
            "has_water": pkg.water_height is not None, "water_height": round(pkg.water_height or 0.0, 3),
            "water_color": b.doc.look.water_color, "holes": "holes.raw" if holes is not None else "",
            "has_volumes": bool(volumes), "include_nav": include_nav, "lod_heights": [*SCREEN_HEIGHTS, LOD_CULL],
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

1. Copy this folder into `Assets/` of a Unity project (2021.3 or newer). For the glTF assets in `assets/`, install
   **glTFast** (`com.unity.cloud.gltfast`) or UnityGLTF; without one of them the objects come in as placeholders.
2. Menu **Tools > Asset Forge > Import {name}**. It creates `Terrain/` (TerrainData, TerrainLayers, materials) and a
   `{name}` GameObject with the terrain, the water plane and every object grouped by layer.

Models with `_lod1` and `_lod2` files get a **LODGroup** that swaps to them when the object is small on screen.

Floating islands, bridges and tunnels come from `{name}.volumes.json` as meshes with a MeshCollider (saved in
`Terrain/`), and the tunnel mouths are cut in the terrain with its holes. `volumes.glb` has the same meshes for other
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
        public string holes; public bool has_volumes; public bool include_nav; public float nav_agent_radius; public float nav_max_slope; public float[] lod_heights;
        public Placement[] placements;
    }

    [System.Serializable] class VolumeMesh
    {
        public string id; public string name; public string kind; public string layer; public string material; public string color;
        public float[] positions; public float[] normals; public float[] uvs; public int[] indices;
    }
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
                if (prefab != null) go = WithLods((GameObject)PrefabUtility.InstantiatePrefab(prefab), p, map, dir);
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
            AssetDatabase.CreateAsset(mesh, outDir + "/" + v.id + ".asset");
            var go = new GameObject(v.name + " (" + v.id + ")");
            go.transform.SetParent(group, false);
            go.isStatic = true;
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            go.AddComponent<MeshCollider>().sharedMesh = mesh;
            go.AddComponent<MeshRenderer>().sharedMaterial = LayerMaterial(outDir, dir, map, v);
        }
    }

    // A material with the textures of a terrain layer (or a flat color when the part has none).
    static Material LayerMaterial(string outDir, string dir, MapData map, VolumeMesh v)
    {
        Layer layer = null;
        foreach (var l in map.layers) if (l.id == v.material) layer = l;
        if (layer == null) return MaterialFor(outDir, v.color, 1f);
        string key = "layer:" + layer.id;
        if (materials.TryGetValue(key, out var m) && m != null) return m;
        m = new Material(LitShader());
        var albedo = AssetDatabase.LoadAssetAtPath<Texture2D>(dir + "/" + layer.albedo);
        m.mainTexture = albedo;
        if (m.HasProperty("_BaseMap")) m.SetTexture("_BaseMap", albedo);
        if (m.HasProperty("_BumpMap"))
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
    static GameObject WithLods(GameObject full, Placement p, MapData map, string dir)
    {
        if (p.lods == null || p.lods.Length == 0 || map.lod_heights == null || map.lod_heights.Length <= p.lods.Length) return full;
        var parts = new List<GameObject> { full };
        foreach (var file in p.lods)
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(dir + "/" + file);
            if (prefab != null) parts.Add((GameObject)PrefabUtility.InstantiatePrefab(prefab));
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
