"""Guards that keep one map document from exhausting the server, and safe strings in engine scenes."""
import numpy as np
import pytest
from pydantic import ValidationError

from forge_map import doc as docmod
from forge_map.noise import poisson_disk


def test_min_distance_and_lists_are_bounded():
    with pytest.raises(ValidationError):
        docmod.ScatterRule(min_distance=0.01)
    with pytest.raises(ValidationError):
        docmod.MapDoc(objects=[docmod.MapObject(x=1, y=1)] * 20001)
    with pytest.raises(ValidationError):
        docmod.MapPath(points=[(0, 0), (1, 1)], width=1e9)


def test_kind_and_team_ids_reject_scene_syntax():
    with pytest.raises(ValidationError):
        docmod.MapObject(x=1, y=1, kind='x"\n[sub_resource type="GDScript"]')
    with pytest.raises(ValidationError):
        docmod.MapObject(x=1, y=1, team='a"b')
    assert docmod.MapObject(x=1, y=1, kind="dead_tree", team="blue").kind == "dead_tree"


def test_poisson_grid_is_bounded_on_huge_maps():
    pts = poisson_disk(16384, 16384, 0.25, 1, limit=10)
    assert isinstance(pts, np.ndarray) and len(pts) <= 10


def test_unknown_format_is_a_value_error():
    with pytest.raises(ValueError):
        docmod.parse({"format": "asset-forge-map/999"})
