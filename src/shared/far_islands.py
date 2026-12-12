"""far_islands.py — Drop the far-away small islands (overseas islands and territories) from a country's outline."""

import shapely
from scipy.spatial import cKDTree

from src.geo.pinpoint import area_km2

# A part is kept when its area (km²) is at least this factor × its distance to the main part × the country's area
FAR_ISLAND_REACH_FACTOR = 0.000001
# The base maps are stricter: it also drops remote islands like Easter Island (Chile), which are bigger than that
BASE_MAP_REACH_FACTOR = 0.000006


def drop_far_islands(outline, factor=FAR_ISLAND_REACH_FACTOR):
    """The outline without its far-away, tiny parts (overseas islands and territories)."""
    if outline is None or outline.is_empty:
        return outline

    parts = [p for p in shapely.get_parts(outline) if p.geom_type == "Polygon" and not p.is_empty]

    if len(parts) < 2:
        return outline

    areas = [area_km2(p) for p in parts]
    main = parts[areas.index(max(areas))]
    total = sum(areas)

    # Vertex-to-vertex distance via a KD-tree: shapely's exact polygon distance is O(n*m) and took ~20 s
    tree = cKDTree(shapely.get_coordinates(main))

    def reach(p):
        return tree.query(shapely.get_coordinates(p))[0].min()

    keep = [
        p for p, a in zip(parts, areas, strict=True) if p is main or a >= factor * reach(p) * total
    ]
    return shapely.union_all(keep) if len(keep) < len(parts) else outline
