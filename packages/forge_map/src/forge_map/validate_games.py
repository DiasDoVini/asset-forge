"""Rules of each kind of game, by `meta["game"]["type"]`: what must be there, what must be reached and what is fair.

Distances are walked on the navigation layer, not measured in a straight line."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Callable, Iterable

import numpy as np

from forge_core.i18n import tr

from . import nav
from .build import Built
from .doc import MapObject
from .geometry import path_points, tightest_bend

if TYPE_CHECKING:
    from .validate import Report


def walk_distances(b: Built, x: float, y: float) -> np.ndarray:
    """Meters on foot from a place to every sample of the build grid (inf = cannot be reached)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    g = b.grid
    walk = nav.walkable(b)
    out = np.full(walk.shape, np.inf)
    rr, cc = np.nonzero(walk)
    if not len(rr):
        return out
    r, c = nav.cell_of(g, x, y)                             # it may stand on a platform or beside a crate
    d = np.hypot((rr - r) * g.dy, (cc - c) * g.dx)
    start = int(np.argmin(d))
    if d[start] > 6:
        return out
    index = np.full(walk.shape, -1)
    index[rr, cc] = np.arange(len(rr))
    rows, cols, cost = [], [], []
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        p = index[:g.rows - dr, max(0, -dc):g.cols - max(0, dc)]
        q = index[dr:, max(0, dc):g.cols + min(0, dc)]
        both = (p >= 0) & (q >= 0)
        rows.append(p[both])
        cols.append(q[both])
        cost.append(np.full(int(both.sum()), math.hypot(dr * g.dy, dc * g.dx)))
    n = len(rr)
    graph = coo_matrix((np.concatenate(cost), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsr()
    out[rr, cc] = dijkstra(graph, directed=False, indices=start)
    return out


def reach(b: Built, dist: np.ndarray, o: MapObject, near: float = 5.0) -> float:
    """Meters on foot to the walkable ground around an object."""
    g = b.grid
    r, c = nav.cell_of(g, o.x, o.y)
    kr, kc = math.ceil(near / g.dy), math.ceil(near / g.dx)
    return float(dist[max(0, r - kr):r + kr + 1, max(0, c - kc):c + kc + 1].min())


def of(b: Built, *kinds: str) -> list[MapObject]:
    return [o for o in b.doc.objects if o.kind in kinds]


def names(items: Iterable) -> str:
    items = list(items)
    return ", ".join(str(getattr(i, "name", i) or i.id) for i in items[:6]) + ("…" if len(items) > 6 else "")


def can_reach(b: Built, rep: Report, start: MapObject | None, targets: list[MapObject]) -> np.ndarray | None:
    rep.add("game.start", start is not None, tr("players have a place to start") if start else tr("there is no place to start (spawn)"))
    if start is None:
        return None
    dist = walk_distances(b, start.x, start.y)
    cut = [o for o in targets if not o.on and not math.isfinite(reach(b, dist, o))]
    rep.add("game.reach", not cut, tr("everything can be reached on foot from the start") if not cut
            else tr("cannot be reached on foot from the start: {names}", names=names(cut)))
    return dist


def racing(b: Built, rep: Report) -> None:
    doc = b.doc
    track = next((p for p in doc.paths if p.closed and p.kind in ("road", "trail", "lane")), None)
    rep.add("race.track", track is not None, tr("the track is a closed loop") if track else tr("a race needs a closed track"))
    if track is None:
        return
    pts = np.asarray(path_points(track), np.float64)
    if math.dist(pts[0], pts[-1]) > 0.01:
        pts = np.r_[pts, pts[:1]]
    run = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    total = float(run[-1])
    marks = sorted(of(b, "checkpoint"), key=lambda o: o.props.get("order", 0))
    away, at = [], []
    for o in marks:
        d = np.hypot(pts[:, 0] - o.x, pts[:, 1] - o.y)
        at.append(float(run[int(np.argmin(d))]))
        if d.min() > track.width / 2:
            away.append(o)
    rep.add("race.checkpoints", len(marks) >= 3 and not away, tr("{n} checkpoints on the track", n=len(marks)) if len(marks) >= 3 and not away
            else tr("checkpoints outside the track: {names}", names=names(away)) if away else tr("a race needs at least three checkpoints"))
    if len(marks) >= 3:
        turns = sum(q < p for p, q in zip(at, at[1:] + at[:1]))
        rep.add("race.order", turns == 1, tr("checkpoints follow the direction of the track") if turns == 1
                else tr("checkpoints are out of order along the track"))
    tight = tightest_bend(pts)
    rep.add("race.bends", tight >= track.width * 0.8, tr("tightest bend: {m} m of radius", m=round(tight, 1)), "warning")
    rep.stats.update({"track_m": round(total), "checkpoints": len(marks), "tightest_bend_m": round(tight, 1)})


def tower_defense(b: Built, rep: Report) -> None:
    doc = b.doc
    core = next(iter(of(b, "core")), None)
    spots, gates = of(b, "build_spot"), of(b, "enemy_spawn")
    lanes = [p for p in doc.paths if p.kind == "lane"]
    rep.add("td.core", core is not None, tr("there is something to defend") if core else tr("there is no core to defend"))
    rep.add("td.gates", bool(gates) and bool(lanes), tr("{n} enemy spawns", n=len(gates)))
    if core is not None:
        dist = walk_distances(b, core.x, core.y)
        cut = [o for o in gates if not math.isfinite(reach(b, dist, o))]
        rep.add("td.reach", not cut, tr("every enemy path gets to the core") if not cut
                else tr("enemies cannot get to the core from: {names}", names=names(cut)))
    on_way = [o for o in spots if lanes and min(np.hypot(*(np.asarray(path_points(p)) - (o.x, o.y)).T).min() - p.width / 2 for p in lanes) < 0.5]
    rep.add("td.spots", len(spots) >= 6 and not on_way, tr("{n} places to build towers", n=len(spots)) if not on_way
            else tr("tower places on the enemy path: {names}", names=names(on_way)), "warning")
    length = sum(float(np.hypot(*np.diff(np.asarray(path_points(p)), axis=0).T).sum()) for p in lanes)
    rep.stats.update({"build_spots": len(spots), "enemy_path_m": round(length)})


def shooter(b: Built, rep: Report) -> None:
    game = b.doc.meta["game"]
    sites = [o for o in of(b, "capture_point") if o.props.get("site")]
    side = {k: next((o for o in of(b, "spawn") if o.team == game.get(k)), None) for k in ("attackers", "defenders")}
    rep.add("fps.sites", len(sites) >= 2, tr("{n} sites", n=len(sites)))
    rep.add("fps.starts", all(side.values()), tr("both sides have a start") if all(side.values()) else tr("one of the sides has no start"))
    if not all(side.values()):
        return
    att, dfn = (walk_distances(b, side[k].x, side[k].y) for k in ("attackers", "defenders"))
    times = {o.props["site"]: (reach(b, att, o), reach(b, dfn, o)) for o in sites}
    cut = [k for k, v in times.items() if not all(math.isfinite(q) for q in v)]
    rep.add("fps.reach", not cut, tr("both sides can walk to every site") if not cut else tr("sites cut off: {names}", names=", ".join(cut)))
    if cut:
        return
    rep.add("fps.timing", all(d < a for a, d in times.values()), tr("defenders get to every site first") if all(d < a for a, d in times.values())
            else tr("attackers get to a site before the defenders"), "warning")
    rep.stats.update({"sites": len(sites), "seconds_to_sites": {k: [round(a / 5, 1), round(d / 5, 1)] for k, (a, d) in times.items()}})


def capture(b: Built, rep: Report) -> None:
    teams = [t.id for t in b.doc.teams[:2]]
    starts = [next((o for o in of(b, "spawn") if o.team == t), None) for t in teams]
    flags, points = of(b, "flag"), of(b, "capture_point")
    good = len(points) >= 1 or {f.team for f in flags} >= set(teams)
    rep.add("ctf.goal", good, tr("{f} flags, {p} points to hold", f=len(flags), p=len(points)) if good else tr("each team needs a flag, or the map a point to hold"))
    rep.add("ctf.starts", len(starts) == 2 and all(starts), tr("both sides have a start") if all(starts) else tr("one of the sides has no start"))
    if len(starts) != 2 or not all(starts):
        return
    dist = [walk_distances(b, o.x, o.y) for o in starts]
    goals = [*flags, *points]
    cut = [o for o in goals if any(not math.isfinite(reach(b, d, o)) for d in dist)]
    rep.add("game.reach", not cut, tr("everything can be reached on foot from the start") if not cut
            else tr("cannot be reached on foot from the start: {names}", names=names(cut)))
    if cut:
        return
    if points:
        far = [sorted(reach(b, d, o) for o in points) for d in dist]
    else:
        far = [[reach(b, d, f) for f in flags if f.team != t] for t, d in zip(teams, dist)]
    worst = max((abs(p - q) / max(p, q, 1) for p, q in zip(*far)), default=0.0)
    rep.add("ctf.fair", worst < 0.1, tr("ways to the goals differ by {n}% between the teams", n=round(worst * 100)), "warning")


def open_world(b: Built, rep: Report) -> None:
    goals = of(b, "loot", "extraction", "camp", "artifact")
    can_reach(b, rep, next(iter(of(b, "spawn")), None), goals)
    if b.doc.meta["game"].get("goal") == "extraction":
        n = len(of(b, "extraction"))
        rep.add("game.extraction", n >= 2, tr("{n} ways out", n=n), "warning")
    rep.stats.update({"loot": len(of(b, "loot")), "places": sum(r.kind == "town" for r in b.doc.regions)})


def dungeon(b: Built, rep: Report) -> None:
    boss = next(iter(of(b, "objective")), None)
    dist = can_reach(b, rep, next(iter(of(b, "spawn")), None), of(b, "objective", "loot", "enemy_spawn"))
    rep.add("dungeon.boss", boss is not None, tr("there is a boss room") if boss else tr("there is no boss (objective)"), "warning")
    if dist is not None and boss is not None:
        far = reach(b, dist, boss)
        rep.stats["boss_m"] = round(far) if math.isfinite(far) else None
    rep.stats["rooms"] = len(b.doc.meta["game"].get("rooms", []))


def vr_waves(b: Built, rep: Report) -> None:
    core = next(iter(of(b, "core", "spawn")), None)
    gates = of(b, "enemy_spawn")
    rep.add("td.gates", len(gates) >= 2, tr("{n} enemy spawns", n=len(gates)))
    close = [o for o in gates if core and math.dist((o.x, o.y), (core.x, core.y)) < 12]
    rep.add("vr.distance", not close, tr("enemies start far enough to be seen coming") if not close
            else tr("enemies start too close to the player: {names}", names=names(close)), "warning")


def vr_climb(b: Built, rep: Report) -> None:
    walls = of(b, "climb_wall")
    goal = next((o for o in of(b, "artifact") if o.props.get("goal")), None)
    rep.add("climb.walls", bool(walls) and goal is not None, tr("{n} climbing walls up to the goal", n=len(walls)) if goal else tr("there is no goal to climb to"))
    start = next(iter(of(b, "spawn")), None)
    if goal is not None and start is not None:
        labels, _ = nav.components(nav.walkable(b))
        top = nav.ground_label(b, labels, goal.x, goal.y)
        up = top in nav.reachable(b, nav.ground_label(b, labels, start.x, start.y))
        rep.add("climb.reach", up, tr("the goal can be reached by climbing") if up else tr("the walls do not lead from the start to the goal"))
    # the ground behind each wall must be about one wall higher than its foot
    bad = []
    for o in walls:
        a = math.radians(o.rotation + 90)                   # it faces away from the rock
        foot, top = (b.height_at(o.x + math.cos(a) * s, o.y + math.sin(a) * s) for s in (2.0, -2.5))
        if abs(top - foot - float(o.props.get("height", 4)) * o.scale) > 1.0:
            bad.append(o)
    rep.add("climb.steps", not bad, tr("every wall ends at a ledge") if not bad else tr("walls that do not end at a ledge: {names}", names=names(bad)))


def vr_anchors(b: Built, rep: Report) -> None:
    """Teleport anchors: on ground to stand on, and none left alone."""
    spots = of(b, "teleport_anchor")
    if not spots:
        rep.add("vr.anchors", False, tr("no teleport anchors: people who cannot use smooth movement are stuck"), "info")
        return
    walk = nav.walkable(b, agent_radius=0.3, include_scatter=False)
    bad = [o for o in spots if not o.on and not walk[nav.cell_of(b.grid, o.x, o.y)]]
    rep.add("vr.anchors", not bad, tr("{n} teleport anchors, all on free ground", n=len(spots)) if not bad
            else tr("teleport anchors on blocked ground: {names}", names=names(bad)), "warning")
    if len(spots) > 1:
        q = np.array([(o.x, o.y) for o in spots])
        d = np.hypot(q[:, None, 0] - q[None, :, 0], q[:, None, 1] - q[None, :, 1]) + np.eye(len(q)) * 1e9
        alone = [o for o, m in zip(spots, d.min(1)) if m > 12]
        rep.add("vr.jump", not alone, tr("teleport anchors are a short jump apart") if not alone
                else tr("teleport anchors too far from any other: {names}", names=names(alone)), "warning")


GAMES: dict[str, Callable[[Built, Report], None]] = {
    "racing": racing, "tower_defense": tower_defense, "shooter": shooter, "capture": capture, "open_world": open_world,
    "dungeon": dungeon, "vr_waves": vr_waves, "vr_climb": vr_climb,
}


def games(b: Built, rep: Report) -> None:
    check = GAMES.get((b.doc.meta.get("game") or {}).get("type"))
    if check:
        check(b, rep)
