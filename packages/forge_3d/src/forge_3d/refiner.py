"""Advanced generation for 3D models (forge_core.refine): generate -> Claude reviews renders -> adjust."""

from __future__ import annotations

from forge_core.i18n import tr
from forge_core.refine import Action, ActionSpec, Brief, Preview, PreviewContext, Refiner, preview_from_image

from . import geometry as g
from .geometry import render as R


class MeshRefiner(Refiner):
    id = "3d.model"
    title = "3D model"
    description = ("Generates a 3D model (from a reference image or text) and adjusts it over iterations: regenerate "
                   "with other parameters, detail regions, edit the shape, texture, clean up and optimize the mesh.")
    default_criteria = [
        "silhouette and proportions faithful to the references (front and side views)",
        "no holes, missing faces, fused limbs or loose pieces",
        "main details readable: face, hands, accessories, weapons",
        "back and sides consistent with the front (nothing flattened or strangely invented)",
    ]

    def initial_action(self, brief: Brief) -> Action:
        opts = brief.params or {}
        common = {k: opts[k] for k in ("target_faces", "height", "octree_resolution") if k in opts}
        if brief.references:
            params = {"input_asset": "$reference", **common}
            if isinstance(opts.get("side_views"), dict):
                params["side_views"] = opts["side_views"]
            return Action(pipeline="3d.image_to_3d", params=params,
                          note=tr("model from the first reference (Hunyuan3D)"))
        return Action(pipeline="3d.text_to_3d", params={"prompt": brief.prompt, **common},
                      note=tr("concept image in the project style -> model (Hunyuan3D)"))

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec("3d.image_to_3d",
                       tr("start over from the reference when the overall shape is wrong (silhouette, proportions, "
                          "fused parts). Changing the seed is usually enough. Methods: trellis2 (default when "
                          "available: sharper, optional texture) or hunyuan3d-2.1 (faster, used with extra views)."),
                       tr("{\"input_asset\": \"$reference\", \"seed\": 1234, \"generator\": \"trellis2\"|\"hunyuan3d-2.1\", "
                          "\"trellis\": {\"resolution\": 1024|1536, \"texture\": true}, \"hunyuan\": {\"octree_resolution\": "
                          "384|512}, \"side_views\": {\"left\"|\"back\"|\"right\": \"<image ref>\"} (optional; left = the "
                          "object's own left side)}")),
            ActionSpec("3d.text_to_3d",
                       tr("start over without a reference (text only), with another seed or a more precise prompt"),
                       '{"prompt": "...", "asset_type": "object|character|creature|building|vehicle|weapon", "seed": 1234}'),
            ActionSpec("3d.refine_region",
                       tr("a region has little detail or is deformed (blurry face, hands without fingers, misshapen "
                          "weapon): regenerates only that region with much more detail from the source image and "
                          "stitches it into the model. Takes ~5 min; one region at a time."),
                       tr("{\"input_asset\": \"$current\", \"region\": {\"image_box\": [x0, y0, x1, y1]}} with fractions "
                          "0..1 of the REFERENCE image (the front), tight around the part; or {\"region\": {\"prompt\": "
                          "\"the face\"}} (located automatically). \"octree_resolution\": 384|512 (optional).")),
            ActionSpec("3d.ai_edit",
                       tr("change the shape or add/remove something (\"taller hat\", \"remove the cape\", \"arms open\"): "
                          "edits the source image and regenerates the model"),
                       tr("{\"input_asset\": \"$current\", \"instruction\": \"<the change, in English, concise>\"}")),
            ActionSpec("3d.repair",
                       tr("loose or floating pieces, holes, broken surface. reconstruct_surface=true only for large "
                          "holes or a very broken surface: it deletes thin parts (handles, rods, thin weapons, "
                          "hair); with thin parts use false. An open mesh without visible holes does not need "
                          "repair."),
                       '{"input_asset": "$current", "reconstruct_surface": false, "min_component_ratio": 0.02}'),
            ActionSpec("3d.transform",
                       tr("wrong orientation or scale (lying down, tilted, size off from the request)"),
                       '{"input_asset": "$current", "rotate_deg": [x, y, z], "target_height": 1.8, "pivot": "bottom_center"}'),
            ActionSpec("3d.simplify",
                       tr("too many triangles for the requested budget (shape already good)"),
                       '{"input_asset": "$current", "target_faces": 20000}'),
            ActionSpec("3d.lowpoly",
                       tr("the request is a faceted low poly style"),
                       '{"input_asset": "$current", "target_faces": 1500}'),
            ActionSpec("3d.texture_ai",
                       tr("the shape is approved and color/texture is missing, or the texture is blurry/wrong. Use "
                          "last: shape changes after this lose the texture."),
                       tr("{\"input_asset\": \"$current\", \"method\": \"hunyuan3d-paint\"} (best) or \"project\" (uses real views)")),
        ]

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        store = ctx.project.store
        files = store.files_of(ctx.asset, "primary")
        mesh_file = next((f for f in files if f.suffix.lower() in g.MESH_EXTENSIONS), None)
        if mesh_file is None:
            return []
        mesh = g.load_mesh(mesh_file)
        if mesh_file.suffix.lower() in (".stl", ".3mf", ".ply"):  # Z-up formats: show them standing
            from .pipelines import Y_UP_TO_Z_UP
            import numpy as np

            mesh.apply_transform(np.linalg.inv(Y_UP_TO_Z_UP))
        stats = g.mesh_stats(mesh)
        info = (tr("{faces:,} triangles, {components} loose parts, {watertight}, {extents:.2f} tall", faces=stats['faces'], components=stats['components'], watertight=tr("closed") if stats['watertight'] else tr("open"), extents=stats['extents'][1])).replace(",", ".")
        out = [
            preview_from_image(R.views_sheet(mesh, size=384), ctx, "views.png",
                               tr("views (front, 3/4, left side, back, right side, top) — {info}", info=info)),
            preview_from_image(R.render_view(mesh, 0.0, 5.0, size=768), ctx, "front.png", tr("front (enlarged, for details)")),
            preview_from_image(R.render_view(mesh, 40.0, 12.0, size=768), ctx, "three_quarter.png", tr("3/4 front-left (enlarged)")),
            preview_from_image(R.render_view(mesh, 0.0, 5.0, size=640, wireframe=True), ctx, "wireframe.png",
                               tr("front wireframe (topology and triangle density)")),
        ]
        uv = R.uv_sheet(mesh)
        if uv is not None:
            out.append(preview_from_image(uv, ctx, "uv.png", tr("texture sheet with the UV layout")))
        return out

    def critic_guidance(self) -> str:
        return (
            "You review AI-generated 3D models (Hunyuan3D) from renders. Always compare with the references.\nTypical "
            "Hunyuan3D pitfalls:\n- thin parts fused or missing (fingers, handles, hilts, thin weapons, hair); thin "
            "weapons sometimes come out tilted in depth (check the side views);\n- invented back and sides: "
            "flattened, bloated or inconsistent with the front (check the back and side views);\n- face and hands "
            "blurred by lack of resolution: use 3d.refine_region on the region, don't regenerate everything;\n- loose "
            "pieces floating, holes, wavy or jagged surface (3d.repair with reconstruct_surface=false preserves thin "
            "parts; true only for large holes);\n- scale/orientation: the model must stand upright, facing the camera "
            "of the 'front' view;\n- texture: blurry back or repeating the front, washed-out colors, visible "
            "seams.\nPriority: overall shape (regenerate with another seed) > local details (refine_region) > cleanup "
            "(repair) > texture (texture_ai last). Shape changes after texturing erase the texture.\nThe 'left side' "
            "view shows the object's own left side. Renders are gray when there is no texture: that is expected, do "
            "not penalize the lack of color if texture has not been requested yet."
        )


REFINERS = [MeshRefiner()]
