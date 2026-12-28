"""Map validators: generic checks (bounds, water, overlaps, missing assets, walkable paths, lane navigation) and, for
MOBA maps, the genre rules (lanes link both bases, towers and inhibitors per lane, one core per team, neutral
objectives, jungle camps and symmetry)."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from forge_core.i18n import tr

from . import nav, outline
from .build import Built
from .geometry import Grid, path_points, point_in_polygon
from .kinds import kind
from .terrain import raised_walls
from .validate_games import games, vr_anchors
from .volumes import mouths


@dataclass
class Check:
    id: str
    ok: bool
    message: str
    level: str = "error"     # error | warning | info


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks if c.level == "error")

    def add(self, cid: str, ok: bool, message: str, level: str = "error") -> None:
        self.checks.append(Check(cid, bool(ok), message, level))

    def summary(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": sum(1 for c in self.checks if not c.ok and c.level == "error"),
                "warnings": sum(1 for c in self.checks if not c.ok and c.level == "warning"),
                "checks": len(self.checks), **self.stats}

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": [asdict(c) for c in self.checks], "stats": self.stats}

    def to_markdown(self) -> str:
        lines = [tr("# Map report"), ""]
        for c in self.checks:
            mark = "✅" if c.ok else ("❌" if c.level == "error" else "⚠️")
            lines.append(f"- {mark} **{c.id}** — {c.message}")
        lines += ["", tr("## Stats"), ""] + [f"- {k}: {v}" for k, v in self.stats.items()]
        return "\n".join(lines) + "\n"


def _on_walkable(b: Built, x: float, y: float) -> bool:
    """On a lane, road or trail."""
    for p in b.doc.paths:
        if p.kind in ("lane", "road", "trail") and len(p.points) >= 2:
            if b.grid.sample(b.grid.path_distance(p), x, y) <= p.width / 2:
                return True
    return False


def generic(b: Built, rep: Report) -> None:
    doc = b.doc
    W, H = doc.size
    out = [o.name or o.id for o in doc.objects if not (0 <= o.x <= W and 0 <= o.y <= H)]
    rep.add("bounds", not out, tr("every object is inside the map") if not out
            else tr("objects outside the map: {names}", names=", ".join(out[:8])))
    if doc.outline is not None or doc.body is not None:
        lost = outline.left_out(doc)
        names = [n for v in lost.values() for n in v]
        rep.add("outline", not names, tr("everything stands inside the shape of the map") if not names
                else tr("outside the shape of the map: {names}", names=", ".join(names[:8])))
        rep.add("outline.area", outline.area(doc) > 0, tr("the shape has ground to stand on"))
        rep.stats.update({k: v for k, v in outline.stats(doc).items() if v is not None})
    wet = [o.name or o.id for o in doc.objects if not o.on and kind(o.kind).category not in ("objective",)
           and b.grid.sample(b.water, o.x, o.y) > 0.5]
    rep.add("water", not wet, tr("no structure stands in water") if not wet
            else tr("objects in water: {names}", names=", ".join(wet[:8])), "warning")
    blocking = [o for o in doc.objects if kind(o.kind).blocks]
    overlaps = []
    for i, a in enumerate(blocking):
        ra = (a.radius or kind(a.kind).radius) * a.scale
        for c in blocking[i + 1:]:
            if a.on != c.on:
                continue
            rc = (c.radius or kind(c.kind).radius) * c.scale
            if (a.x - c.x) ** 2 + (a.y - c.y) ** 2 < (ra + rc) ** 2 * 0.8:
                overlaps.append(f"{a.name or a.id} × {c.name or c.id}")
    rep.add("overlaps", not overlaps, tr("no blocking objects overlap") if not overlaps
            else tr("overlapping objects: {pairs}", pairs="; ".join(overlaps[:6])), "warning")
    refs = sorted({r for r in [*(o.asset for o in doc.objects), *(i.asset for s in doc.scatter for i in s.items)] if r})
    missing = [r for r in refs if b.resolver.resolve(r) is None]
    rep.add("assets", not missing, tr("{n} asset references resolve", n=len(refs)) if not missing
            else tr("assets not found: {refs}", refs=", ".join(missing[:8])), "warning")
    placeholders = sum(1 for o in doc.objects if not o.asset)
    rep.add("placeholders", placeholders == 0, tr("every object has an asset") if placeholders == 0
            else tr("{n} objects use placeholder shapes (generate or pick assets)", n=placeholders), "info")
    blocked = [o.name or o.id for o in blocking if not o.on and kind(o.kind).category in ("vegetation", "rock", "building")
               and _on_walkable(b, o.x, o.y)]
    rep.add("paths_clear", not blocked, tr("lanes, roads and trails are clear") if not blocked
            else tr("objects block a path: {names}", names=", ".join(blocked[:8])), "warning")
    pads = [o for o in doc.objects if o.kind == "jump_pad"]
    if pads:
        lost = [o.name or o.id for o in pads if o.target is None or not (0 <= o.target[0] <= W and 0 <= o.target[1] <= H)
                or not (outline.contains(doc, *o.target) or b.volumes.island_at(*o.target))]
        rep.add("jump_pads", not lost, tr("every jump pad has a target on the map") if not lost
                else tr("jump pads without a target on the map: {names}", names=", ".join(lost[:8])), "warning")
    walls = raised_walls(doc)
    if walls:
        # heights stop at height_scale: a wall on high ground loses its top there
        def tops(p) -> float:
            band = b.grid.band(path_points(p), p.width / 2 + b.grid.cell, 0)
            return float(b.heights[band[0]][band[1] <= 0].max(initial=0)) if band else 0.0

        cut = [p.name or p.id for p in walls if tops(p) >= 1]
        rep.add("wall_height", not cut, tr("walls fit under the maximum terrain height") if not cut
                else tr("walls cut at the maximum terrain height (raise height_scale): {names}", names=", ".join(cut[:8])),
                "warning")
    shallow = [f"{x.name or x.id} ({q.missing:.1f} m)" for x, q in
               [*((r.path, r) for r in b.grid.water.rivers.values()), *((k.region, k) for k in b.grid.water.lakes.values())]
               if q.missing > 0.05]
    if b.grid.water.rivers or b.grid.water.lakes:
        rep.add("water_depth", not shallow, tr("rivers and lakes fit in the ground") if not shallow
                else tr("no room to dig (raise the base level of the terrain): {names}", names=", ".join(shallow[:8])),
                "warning")
        rep.stats.update({"rivers": len(b.grid.water.rivers), "waterfalls": len(b.grid.water.falls)})
    navigation(b, rep)
    volumes(b, rep)
    rep.stats.update({"objects": len(doc.objects), "scatter_instances": len(b.instances), "paths": len(doc.paths),
                      "regions": len(doc.regions), "materials": len(doc.materials),
                      "max_height_m": round(float(b.height_m.max()), 2)})


def navigation(b: Built, rep: Report) -> None:
    """nav.lanes: both ends of every lane lie in the same walkable component (see nav.py)."""
    mask = nav.walkable(b)
    labels, n = nav.components(mask)
    rep.stats.update({"walkable_ratio": nav.walkable_ratio(b, mask), "nav_components": n})
    lanes = [p for p in b.doc.paths if p.kind == "lane" and len(p.points) >= 2]
    if not lanes:
        return
    cut = [p.name or p.id for p in lanes
           if not (la := nav.path_end_label(b, labels, p, False)) or la != nav.path_end_label(b, labels, p, True)]
    rep.add("nav.lanes", not cut, tr("an agent can walk every lane end to end ({n} lanes)", n=len(lanes)) if not cut
            else tr("lanes cut by water, obstacles, walls or slopes: {names}", names=", ".join(cut[:8])))


def volumes(b: Built, rep: Report) -> None:
    """Islands, bridges and tunnels: they are where they should be and a hero can get to them."""
    doc, v = b.doc, b.volumes
    stray = [o.name or o.id for o in doc.objects if o.on and (
        v.surface(o.on) is None or (o.on in v.islands and not v.islands[o.on].contains(o.x, o.y)))]
    if stray:
        rep.add("standing", False, tr("objects off the island, bridge or tunnel they stand on: {names}",
                                      names=", ".join(stray[:8])))
    named = {i.id: i.name or i.id for i in [*doc.islands, *doc.bridges, *doc.tunnels]}
    names = lambda ids: ", ".join(named[i] for i in list(ids)[:8])  # noqa: E731
    if doc.islands:
        flat = [i.id for i in doc.islands if i.id not in v.islands]
        sunk = [i for i, s in v.islands.items()
                if (m := b.grid.polygon_mask([tuple(q) for q in s.ring])).any()
                and float(b.height_m[m].max()) > float(s.bottom[s.edge > 0].min())]
        rep.add("islands", not (flat or sunk), tr("{n} floating islands clear of the ground", n=len(doc.islands))
                if not (flat or sunk) else tr("islands that touch the ground or have no area: {names}",
                                              names=names([*flat, *sunk])), "warning")
        got = nav.reachable(b)
        cut = [i for i in v.islands if i not in got]
        rep.add("islands.access", not cut, tr("every island can be reached (bridge, jump pad or portal)") if not cut
                else tr("islands without a way up (add a bridge, a jump pad or a portal): {names}", names=names(cut)),
                "warning")
    if doc.bridges:
        steep = [i.id for i in doc.bridges if i.id not in v.bridges or v.bridges[i.id].slope > 40]
        rep.add("bridges", not steep, tr("{n} bridges can be walked", n=len(doc.bridges)) if not steep
                else tr("bridges too steep or without length: {names}", names=names(steep)), "warning")
    if doc.tunnels:
        open_ = [i.id for i in doc.tunnels if i.id not in v.tunnels or v.tunnels[i.id].roof is None]
        rep.add("tunnels", not open_, tr("{n} tunnels run under the ground", n=len(doc.tunnels)) if not open_
                else tr("tunnels that never get under the ground (make them longer, steeper or lower): {names}",
                        names=names(open_)), "warning")
        deep = [i for i, p in v.tunnels.items() if p.roof and min(np.interp(p.roof, p.s, p.floor)) < 0]
        rep.add("tunnels.depth", not deep, tr("the ways down to the tunnels fit in the terrain") if not deep
                else tr("tunnels whose mouth lies under the lowest terrain height (raise the terrain base): {names}",
                        names=names(deep)), "warning")
        thin = [i for i, p in v.tunnels.items() if p.roof and p.tunnel.width < b.grid.cell * 2]
        if thin:
            rep.add("tunnels.width", False, tr("tunnels narrower than two terrain samples (raise the resolution or the "
                                               "width): {names}", names=names(thin)), "warning")
        labels, _ = nav.components(nav.walkable(b))
        shut = [i for i, p in v.tunnels.items() if not all(nav.ground_label(b, labels, *m) for m in mouths(p))]
        rep.add("tunnels.mouths", not shut, tr("both mouths of every tunnel can be walked into") if not shut
                else tr("tunnels with a blocked mouth: {names}", names=names(shut)), "warning")


def _team_base(b: Built, team: str | None):
    return next((r for r in b.doc.regions if r.kind == "base" and r.team == team), None)


def _reachable(b: Built, lane) -> bool:
    """The lane is one connected walkable strip (no gap or water without a ford)."""
    g: Grid = b.grid
    d = g.path_distance(lane)
    strip = d <= lane.width / 2
    if not strip.any():
        return False
    from scipy import ndimage

    walk = strip & (b.water < 0.5)
    labels, n = ndimage.label(walk)
    if n == 0:
        return False
    pts = path_points(lane)
    a, z = pts[0], pts[-1]
    la = labels[min(g.rows - 1, round(a[1] / g.dy)), min(g.cols - 1, round(a[0] / g.dx))]
    lz = labels[min(g.rows - 1, round(z[1] / g.dy)), min(g.cols - 1, round(z[0] / g.dx))]
    return la != 0 and la == lz


def moba(b: Built, rep: Report) -> None:
    doc = b.doc
    lanes = [p for p in doc.paths if p.kind == "lane"]
    teams = [t.id for t in doc.teams[:2]]
    rep.add("moba.teams", len(teams) == 2, tr("two teams: {teams}", teams=", ".join(teams)) if len(teams) == 2
            else tr("a MOBA needs two teams"))
    rep.add("moba.lanes", len(lanes) >= 1, tr("{n} lanes", n=len(lanes)))
    for t in teams:
        cores = [o for o in doc.objects if o.kind == "core" and o.team == t]
        rep.add(f"moba.core.{t}", len(cores) == 1, tr("team {team}: {n} core(s) (expected 1)", team=t, n=len(cores)))
        base = _team_base(b, t)
        rep.add(f"moba.base.{t}", base is not None and all(point_in_polygon(c.x, c.y, base.polygon) for c in cores),
                tr("team {team}: the core is inside its base", team=t))
        for lane in lanes:
            lname = lane.id.removeprefix("path-lane-")
            towers = [o for o in doc.objects if o.kind == "tower" and o.team == t and o.props.get("lane") == lname]
            inhibs = [o for o in doc.objects if o.kind == "inhibitor" and o.team == t and o.props.get("lane") == lname]
            rep.add(f"moba.towers.{t}.{lname}", len(towers) >= 2,
                    tr("team {team}, lane {lane}: {n} towers", team=t, lane=lname, n=len(towers)))
            rep.add(f"moba.inhibitor.{t}.{lname}", len(inhibs) == 1,
                    tr("team {team}, lane {lane}: {n} inhibitor(s)", team=t, lane=lname, n=len(inhibs)))
    bases = [_team_base(b, t) for t in teams]
    for lane in lanes:
        pts = path_points(lane)
        ends = [pts[0], pts[-1]]
        links = len(teams) == 2 and all(bases) and (
            any(point_in_polygon(*e, bases[0].polygon) for e in ends) and any(point_in_polygon(*e, bases[1].polygon)
                                                                              for e in ends))
        rep.add(f"moba.link.{lane.id}", links, tr("{lane} links both bases", lane=lane.name or lane.id))
        rep.add(f"moba.walk.{lane.id}", _reachable(b, lane), tr("{lane} is walkable end to end", lane=lane.name or lane.id))
    objectives = [o for o in doc.objects if o.kind == "objective"]
    rep.add("moba.objectives", len(objectives) >= 2, tr("{n} neutral objectives", n=len(objectives)))
    camps = [o for o in doc.objects if o.kind in ("camp", "buff_camp")]
    rep.add("moba.camps", len(camps) >= 4 and len(camps) % 2 == 0, tr("{n} jungle camps", n=len(camps)))
    rep.add("moba.artifacts", any(o.kind == "artifact" for o in doc.objects),
            tr("{n} artifacts", n=sum(1 for o in doc.objects if o.kind == "artifact")), "warning")
    # every team-A object has a team-B twin at the mirrored spot
    flip_y = doc.meta.get("symmetry", "point") == "point"
    c = doc.terrain.canvas
    W, H = (c[0] * 2 + c[2], c[1] * 2 + c[3]) if c else doc.size
    if len(teams) == 2:
        err = []
        for o in doc.objects:
            if o.team != teams[0]:
                continue
            twin = [c for c in doc.objects if c.team == teams[1] and c.kind == o.kind]
            if twin:
                err.append(min(np.hypot(W - o.x - c.x, (H - o.y if flip_y else o.y) - c.y) for c in twin))
        worst = max(err) if err else 0.0
        rep.add("moba.symmetry", worst < 1.0, tr("mirror symmetry error: {m} m", m=round(float(worst), 2)), "warning")
    rep.stats.update({"lanes": len(lanes), "towers": sum(1 for o in doc.objects if o.kind == "tower"),
                      "inhibitors": sum(1 for o in doc.objects if o.kind == "inhibitor"),
                      "cores": sum(1 for o in doc.objects if o.kind == "core"), "camps": len(camps),
                      "objectives": len(objectives)})


def cut_ways(b: Built) -> list[str]:
    """Lanes, roads and trails that run into the open trench of a tunnel, away from its mouth."""
    out = []
    ways = [(p, np.asarray(path_points(p))) for p in b.doc.paths if p.kind in ("lane", "road", "trail") and len(p.points) >= 2]
    for t in b.grid.tunnels.values():
        s0, s1 = t.roof or (math.inf, math.inf)
        skip = t.tunnel.width                       # a way may well start at the mouth
        ends = np.minimum(t.s, t.length - t.s) > skip
        trench = t.line[((t.s < s0) | (t.s > s1)) & ends & (t.ground - t.floor > 1.0)]
        if not len(trench):
            continue
        for p, pts in ways:
            run = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
            at = np.arange(0, run[-1], 1.0)
            q = np.stack([np.interp(at, run, pts[:, 0]), np.interp(at, run, pts[:, 1])], 1)
            if len(q) and np.hypot(q[:, None, 0] - trench[None, :, 0], q[:, None, 1] - trench[None, :, 1]).min() < 1.5:
                out.append(p.name or p.id)
    return out


def vr(b: Built, rep: Report) -> None:
    """Comfort in a headset: gentle slopes on the ways people walk, room to pass, railings, jumps that are not too long."""
    doc, g = b.doc, b.grid
    steep, narrow = [], []
    for p in doc.paths:
        if p.kind not in ("lane", "road", "trail") or len(p.points) < 2:
            continue
        pts = np.asarray(path_points(p))
        run = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
        s = np.arange(0, run[-1], 2.0)
        if len(s) < 2:
            continue
        z = np.array([b.height_at(float(np.interp(q, run, pts[:, 0])), float(np.interp(q, run, pts[:, 1]))) for q in s])
        slope = float(np.degrees(np.arctan(np.percentile(np.abs(np.diff(z)) / 2.0, 95))))
        if slope > (22 if p.kind == "lane" else 32):
            steep.append(f"{p.name or p.id} ({slope:.0f}°)")
        if p.width < (6 if p.kind == "lane" else 2.5):
            narrow.append(p.name or p.id)
    narrow += [t.name or t.id for t in doc.tunnels if t.width < 3 or t.height < 3]
    rep.add("vr.slopes", not steep, tr("ways are gentle enough for VR") if not steep
            else tr("ways too steep for comfort in VR: {names}", names=", ".join(steep[:6])), "warning")
    rep.add("vr.width", not narrow, tr("ways are wide enough for VR") if not narrow
            else tr("ways too narrow for VR: {names}", names=", ".join(narrow[:6])), "warning")
    bare = [i.name or i.id for i in doc.bridges if not i.rails]
    if bare:
        rep.add("vr.rails", False, tr("bridges without rails (people step off the edge): {names}",
                                      names=", ".join(bare[:6])), "warning")
    far = [o.name or o.id for o in doc.objects if o.kind == "jump_pad" and o.target
           and math.hypot(o.target[0] - o.x, o.target[1] - o.y) > 60]
    if far:
        rep.add("vr.jumps", False, tr("jumps longer than 60 m: {names}", names=", ".join(far[:6])), "warning")


def battle_royale(b: Built, rep: Report) -> None:
    doc = b.doc
    places = {r.id.removeprefix("region-poi-"): r for r in doc.regions if r.id.startswith("region-poi-")}
    landings = [o for o in doc.objects if o.kind == "landing"]
    loot = [o for o in doc.objects if o.kind in ("loot", "supply_drop")]
    rep.add("br.places", len(places) >= 4, tr("{n} named places", n=len(places)))
    poor = [r.name for k, r in places.items() if sum(o.props.get("poi") == k for o in loot) < 3]
    rep.add("br.loot", not poor, tr("{n} loot crates, every place has some", n=len(loot)) if not poor
            else tr("places with little loot: {names}", names=", ".join(poor[:6])), "warning")
    labels, _ = nav.components(nav.walkable(b))
    at = [(o, nav.ground_label(b, labels, o.x, o.y)) for o in landings if not o.on]
    main = max({v for _, v in at}, key=[v for _, v in at].count) if at else 0
    cut = [o.name or o.id for o, v in at if v == 0 or v != main]
    rep.add("br.reach", not cut, tr("every place can be walked to from the others") if not cut
            else tr("places cut off from the rest: {names}", names=", ".join(cut[:6])))
    z = doc.zones
    nested = all(math.hypot(q.x - p.x, q.y - p.y) + q.radius <= p.radius + 0.5 for p, q in zip(z, z[1:]))
    rep.add("br.zones", len(z) >= 2 and nested, tr("{n} safe zone circles, one inside the other", n=len(z))
            if len(z) >= 2 and nested else tr("safe zone circles must lie one inside the other (at least two)"), "warning")
    if z:
        rep.add("br.end", b.height_at(z[-1].x, z[-1].y) > (doc.terrain.water_level or -1) * doc.terrain.height_scale,
                tr("the last circle is on dry ground"), "warning")
    rep.stats.update({"places": len(places), "loot": len(loot), "vehicles": sum(o.kind == "vehicle" for o in doc.objects),
                      "zones": len(z), "round_minutes": round(sum(q.wait + q.shrink for q in z) / 60, 1)})


def validate(b: Built) -> Report:
    rep = Report()
    generic(b, rep)
    if b.doc.template == "moba" or (any(o.kind == "core" for o in b.doc.objects) and not b.doc.meta.get("game")):
        moba(b, rep)
    if b.doc.tunnels:
        cut = cut_ways(b)
        if cut:
            rep.add("tunnels.ways", False, tr("the open way down to a tunnel cuts through: {names}",
                                              names=", ".join(cut[:6])), "warning")
    if b.doc.meta.get("vr"):
        vr(b, rep)
        vr_anchors(b, rep)
    if b.doc.template == "battle_royale" or b.doc.zones:
        battle_royale(b, rep)
    games(b, rep)
    return rep
