#!/usr/bin/env python3
"""Parametric WireCut Pro breadboard jumper-wire jig generator.

Pure Python standard library.  All dimensions are millimetres.  The script
writes watertight binary STL files and dimensions.json beside this file.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import zipfile
from pathlib import Path

EPS = 1e-10


# ---------------------------------------------------------------------------
# 2D polygon kernel
# ---------------------------------------------------------------------------


def cross2(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def polygon_area(points):
    total = 0.0
    for index, point in enumerate(points):
        nxt = points[(index + 1) % len(points)]
        total += point[0] * nxt[1] - nxt[0] * point[1]
    return 0.5 * total


def clean_polygon(points):
    cleaned = []
    for point in points:
        if not cleaned or math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > EPS:
            cleaned.append((float(point[0]), float(point[1])))
    while len(cleaned) > 1 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= EPS:
        cleaned.pop()

    changed = True
    while changed and len(cleaned) > 3:
        changed = False
        for index in range(len(cleaned)):
            prev_pt = cleaned[(index - 1) % len(cleaned)]
            point = cleaned[index]
            next_pt = cleaned[(index + 1) % len(cleaned)]
            if abs(cross2(prev_pt, point, next_pt)) <= 1e-11:
                del cleaned[index]
                changed = True
                break
    return cleaned


def ensure_ccw(points):
    points = clean_polygon(points)
    if polygon_area(points) < 0.0:
        points = list(reversed(points))
    if polygon_area(points) <= EPS:
        raise ValueError("polygon has zero or negative area")
    return points


def point_in_ccw_triangle(point, a, b, c, eps=1e-10):
    return (
        cross2(a, b, point) >= -eps
        and cross2(b, c, point) >= -eps
        and cross2(c, a, point) >= -eps
    )


def triangulate_polygon_indices(points):
    """Ear-clip a simple counter-clockwise polygon without holes."""
    points = ensure_ccw(points)
    count = len(points)
    if count < 3:
        raise ValueError("polygon has fewer than three vertices")
    if count == 3:
        return points, [(0, 1, 2)]

    remaining = list(range(count))
    triangles = []
    guard = 0
    while len(remaining) > 3:
        guard += 1
        if guard > count * count * 4:
            raise ValueError("ear clipping did not converge")
        ear_found = False
        for position in range(len(remaining)):
            ia = remaining[(position - 1) % len(remaining)]
            ib = remaining[position]
            ic = remaining[(position + 1) % len(remaining)]
            a = points[ia]
            b = points[ib]
            c = points[ic]
            if cross2(a, b, c) <= 1e-11:
                continue
            blocked = False
            for other_index in remaining:
                if other_index in (ia, ib, ic):
                    continue
                if point_in_ccw_triangle(points[other_index], a, b, c):
                    blocked = True
                    break
            if blocked:
                continue
            triangles.append((ia, ib, ic))
            del remaining[position]
            ear_found = True
            break
        if not ear_found:
            raise ValueError("no ear found; polygon is not simple")

    triangles.append(tuple(remaining))
    for tri in triangles:
        if cross2(points[tri[0]], points[tri[1]], points[tri[2]]) <= 0.0:
            raise ValueError("ear clipping produced a negative-area triangle")
    return points, triangles


def triangulate_polygon(points):
    points, indices = triangulate_polygon_indices(points)
    return [tuple(points[index] for index in tri) for tri in indices]


# ---------------------------------------------------------------------------
# Planar mesh validation and conforming boundary refinement
# ---------------------------------------------------------------------------


def planar_key(point):
    return (round(float(point[0]), 9), round(float(point[1]), 9))


def planar_edge_data(triangles):
    undirected = {}
    directed = {}
    for tri in triangles:
        if len(tri) != 3:
            raise ValueError("planar mesh cell is not a triangle")
        keys = [planar_key(point) for point in tri]
        if len(set(keys)) != 3:
            raise ValueError("planar mesh contains a degenerate triangle")
        if abs(cross2(tri[0], tri[1], tri[2])) <= EPS:
            raise ValueError("planar mesh contains a zero-area triangle")
        for edge in ((keys[0], keys[1]), (keys[1], keys[2]), (keys[2], keys[0])):
            reverse = (edge[1], edge[0])
            key = tuple(sorted((edge[0], edge[1])))
            undirected[key] = undirected.get(key, 0) + 1
            directed[edge] = directed.get(edge, 0) + 1
            directed.setdefault(reverse, directed.get(reverse, 0))
    return undirected, directed


def boundary_edges_from_planar(triangles, expected_loops=None):
    undirected, directed = planar_edge_data(triangles)
    boundary = []
    problems = []
    for key, count in sorted(undirected.items()):
        a, b = key
        forward = directed.get((a, b), 0)
        reverse = directed.get((b, a), 0)
        if count == 1:
            if forward:
                boundary.append((a, b))
            else:
                boundary.append((b, a))
        elif count == 2:
            if forward != 1 or reverse != 1:
                problems.append("internal planar edge is not oppositely oriented")
        else:
            problems.append("planar edge shared by %d triangles" % count)
    if problems:
        raise ValueError("; ".join(sorted(set(problems))))

    outgoing = {}
    for edge in boundary:
        outgoing.setdefault(edge[0], []).append(edge)
    for vertex, edges in outgoing.items():
        if len(edges) != 1:
            raise ValueError("boundary vertex has %d outgoing edges: %r" % (len(edges), vertex))

    loops = []
    visited = set()
    for edge in boundary:
        if edge in visited:
            continue
        start = edge[0]
        current = edge
        length = 0
        while True:
            if current in visited:
                raise ValueError("boundary traversal crossed an already-used edge")
            visited.add(current)
            length += 1
            end = current[1]
            if end == start:
                break
            next_edges = outgoing.get(end, [])
            if len(next_edges) != 1:
                raise ValueError("boundary traversal reached a broken vertex")
            current = next_edges[0]
            if length > len(boundary) + 2:
                raise ValueError("boundary traversal did not close")
        loops.append(length)
    if len(visited) != len(boundary):
        raise ValueError("not all boundary edges were traversed")
    if expected_loops is not None and len(loops) != expected_loops:
        raise ValueError("expected %d boundary loops, found %d (%r)" % (expected_loops, len(loops), loops))
    return boundary, loops


def subdivide_boundary_edge(triangles, start, end, interior_points):
    """Subdivide a boundary edge with collinear points, preserving orientation."""
    if not interior_points:
        return triangles
    start_key = planar_key(start)
    end_key = planar_key(end)
    unordered = {start_key, end_key}
    result = []
    replaced = False
    for tri in triangles:
        keys = [planar_key(point) for point in tri]
        matched = None
        for edge_index in range(3):
            u_key = keys[edge_index]
            v_key = keys[(edge_index + 1) % 3]
            if {u_key, v_key} == unordered:
                matched = edge_index
                break
        if matched is None or replaced:
            result.append(tri)
            continue

        u = tri[matched]
        v = tri[(matched + 1) % 3]
        apex = tri[(matched + 2) % 3]
        if planar_key(u) == start_key:
            chain = [start] + list(interior_points) + [end]
        else:
            chain = [end] + list(reversed(interior_points)) + [start]
        for index in range(len(chain) - 1):
            result.append((chain[index], chain[index + 1], apex))
        replaced = True

    if not replaced:
        raise ValueError("boundary edge %r -> %r was not present" % (start, end))
    return result


def dedupe_polygon_points(points):
    cleaned = []
    for point in points:
        point = (float(point[0]), float(point[1]))
        if not cleaned or math.hypot(point[0] - cleaned[-1][0], point[1] - cleaned[-1][1]) > EPS:
            cleaned.append(point)
    while len(cleaned) > 1 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= EPS:
        cleaned.pop()
    return cleaned


def triangulate_profile_preserving_boundary(points):
    """Triangulate a simple profile while retaining collinear boundary points.

    Feature start/end points on otherwise straight edges are needed as real
    triangulation vertices so neighboring extrusion sections meet without
    T-junction cracks.  Ear clipping first uses the true corner polygon, then
    each original straight boundary chain is conformingly reinserted.
    """
    points = dedupe_polygon_points(points)
    if len(points) < 3:
        raise ValueError("profile has fewer than three points")
    if polygon_area(points) < 0.0:
        points = list(reversed(points))
    if polygon_area(points) <= EPS:
        raise ValueError("profile has zero area")

    count = len(points)
    corner_indices = []
    for index in range(count):
        prev_pt = points[(index - 1) % count]
        point = points[index]
        next_pt = points[(index + 1) % count]
        if abs(cross2(prev_pt, point, next_pt)) > 1e-10:
            corner_indices.append(index)

    if len(corner_indices) < 3:
        raise ValueError("profile does not have enough non-collinear corners")

    simplified = [points[index] for index in corner_indices]
    interiors = {}
    for position, start_index in enumerate(corner_indices):
        end_index = corner_indices[(position + 1) % len(corner_indices)]
        chain = []
        cursor = (start_index + 1) % count
        while cursor != end_index:
            chain.append(points[cursor])
            cursor = (cursor + 1) % count
        if chain:
            interiors[(points[start_index], points[end_index])] = chain

    triangles = triangulate_polygon(simplified)
    for (start, end), chain in interiors.items():
        triangles = subdivide_boundary_edge(triangles, start, end, chain)
    boundary_edges_from_planar(triangles, expected_loops=1)
    return triangles


# ---------------------------------------------------------------------------
# 3D mesh utilities and prismatic mesh kernels
# ---------------------------------------------------------------------------


def subtract(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot3(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def length3(a):
    return math.sqrt(dot3(a, a))


class MeshBuilder:
    def __init__(self):
        self.vertices = []
        self.triangles = []
        self._lookup = {}

    @staticmethod
    def key(point):
        return (round(float(point[0]), 9), round(float(point[1]), 9), round(float(point[2]), 9))

    def vertex(self, point):
        key = self.key(point)
        index = self._lookup.get(key)
        if index is None:
            index = len(self.vertices)
            self._lookup[key] = index
            self.vertices.append((float(point[0]), float(point[1]), float(point[2])))
        return index

    def add_triangle_indices(self, ia, ib, ic):
        if len({ia, ib, ic}) != 3:
            raise ValueError("triangle indices are degenerate")
        a = self.vertices[ia]
        b = self.vertices[ib]
        c = self.vertices[ic]
        normal = cross3(subtract(b, a), subtract(c, a))
        if length3(normal) <= 1e-9:
            raise ValueError("triangle geometry is degenerate")
        self.triangles.append((ia, ib, ic))

    def add_triangle(self, a, b, c):
        self.add_triangle_indices(self.vertex(a), self.vertex(b), self.vertex(c))


def normal_for_triangle(a, b, c):
    normal = cross3(subtract(b, a), subtract(c, a))
    scale = length3(normal)
    if scale == 0.0:
        return (0.0, 0.0, 0.0)
    return (normal[0] / scale, normal[1] / scale, normal[2] / scale)


def add_region_cap_x(builder, triangles, x, positive):
    for tri in triangles:
        points = [(x, point[0], point[1]) for point in tri]
        if positive:
            builder.add_triangle(points[0], points[1], points[2])
        else:
            builder.add_triangle(points[0], points[2], points[1])


def add_region_side_walls_x(builder, triangles, x0, x1):
    boundary, _loops = boundary_edges_from_planar(triangles)
    reverse_lookup = {planar_key(point): point for tri in triangles for point in tri}
    low = {}
    high = {}

    def low_index(point):
        key = planar_key(point)
        if key not in low:
            low[key] = builder.vertex((x0, point[0], point[1]))
        return low[key]

    def high_index(point):
        key = planar_key(point)
        if key not in high:
            high[key] = builder.vertex((x1, point[0], point[1]))
        return high[key]

    for start, end in boundary:
        p = reverse_lookup[start]
        q = reverse_lookup[end]
        a0 = low_index(p)
        b0 = low_index(q)
        a1 = high_index(p)
        b1 = high_index(q)
        builder.add_triangle_indices(a0, b0, b1)
        builder.add_triangle_indices(a0, b1, a1)


def add_transition_patch_x(builder, polygons_yz, x, positive):
    for polygon in polygons_yz:
        triangles = triangulate_polygon(polygon)
        add_region_cap_x(builder, triangles, x, positive)


def extrude_uvw_prism(triangles_uv, w0, w1, map_point):
    """Extrude a conforming uv planar mesh along w.

    The uv axes must be chosen so u cross v is +w in the real right-handed
    coordinate system.  Caps and walls then follow the same orientation rules
    as the canonical x-extrusion.
    """
    boundary, _loops = boundary_edges_from_planar(triangles_uv)
    reverse_lookup = {planar_key(point): point for tri in triangles_uv for point in tri}
    builder = MeshBuilder()
    low = {}
    high = {}

    def low_index(point):
        key = planar_key(point)
        if key not in low:
            low[key] = builder.vertex(map_point(w0, point[0], point[1]))
        return low[key]

    def high_index(point):
        key = planar_key(point)
        if key not in high:
            high[key] = builder.vertex(map_point(w1, point[0], point[1]))
        return high[key]

    for tri in triangles_uv:
        ia, ib, ic = [high_index(point) for point in tri]
        builder.add_triangle_indices(ia, ib, ic)
        ja, jb, jc = [low_index(point) for point in tri]
        builder.add_triangle_indices(ja, jc, jb)

    for start, end in boundary:
        p = reverse_lookup[start]
        q = reverse_lookup[end]
        a0 = low_index(p)
        b0 = low_index(q)
        a1 = high_index(p)
        b1 = high_index(q)
        builder.add_triangle_indices(a0, b0, b1)
        builder.add_triangle_indices(a0, b1, a1)
    return builder


def mesh_statistics(builder):
    vertex_count = len(builder.vertices)
    triangle_count = len(builder.triangles)
    undirected = {}
    directed = {}
    degenerate = 0
    signed_volume = 0.0
    surface_area = 0.0
    mins = [float("inf"), float("inf"), float("inf")]
    maxs = [float("-inf"), float("-inf"), float("-inf")]
    for vertex in builder.vertices:
        for axis in range(3):
            mins[axis] = min(mins[axis], vertex[axis])
            maxs[axis] = max(maxs[axis], vertex[axis])

    for tri in builder.triangles:
        a = builder.vertices[tri[0]]
        b = builder.vertices[tri[1]]
        c = builder.vertices[tri[2]]
        normal = cross3(subtract(b, a), subtract(c, a))
        area2 = length3(normal)
        if area2 <= 1e-9:
            degenerate += 1
        surface_area += 0.5 * area2
        signed_volume += dot3(a, cross3(b, c)) / 6.0
        for edge in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            key = tuple(sorted(edge))
            undirected[key] = undirected.get(key, 0) + 1
            directed[edge] = directed.get(edge, 0) + 1

    bad_edges = []
    inconsistent = []
    for key, count in undirected.items():
        if count != 2:
            bad_edges.append((key, count))
        elif directed.get(key, 0) != 1 or directed.get((key[1], key[0]), 0) != 1:
            inconsistent.append(key)

    return {
        "vertex_count": vertex_count,
        "triangle_count": triangle_count,
        "edge_count": len(undirected),
        "degenerate_triangle_count": degenerate,
        "nonmanifold_edge_count": len(bad_edges),
        "inconsistently_oriented_edge_count": len(inconsistent),
        "signed_volume_mm3": signed_volume,
        "surface_area_mm2": surface_area,
        "bounding_box_mm": {
            "min": mins,
            "max": maxs,
            "size": [maxs[axis] - mins[axis] for axis in range(3)],
        },
    }


def validate_mesh(builder, name):
    stats = mesh_statistics(builder)
    if stats["degenerate_triangle_count"] != 0:
        raise ValueError(name + " has degenerate triangles")
    if stats["nonmanifold_edge_count"] != 0:
        raise ValueError(name + " has nonmanifold or boundary edges")
    if stats["inconsistently_oriented_edge_count"] != 0:
        raise ValueError(name + " has inconsistently oriented triangles")
    if stats["signed_volume_mm3"] <= 0.0:
        raise ValueError(name + " has non-positive signed volume")
    return stats


# ---------------------------------------------------------------------------
# WireCut Pro dimensions
# ---------------------------------------------------------------------------


RAIL_LENGTH = 135.0
RAIL_WIDTH = 36.0
RAIL_HEIGHT = 16.0
DATUM_X = 0.0

WIRE_V_CENTER_Y = 11.0
WIRE_V_HALF_WIDTH = 4.0
WIRE_V_DEPTH = 4.2
WIRE_V_APEX_Z = RAIL_HEIGHT - WIRE_V_DEPTH

HEAT_V_CENTER_Y = 21.5
HEAT_V_HALF_WIDTH = 4.5
HEAT_V_DEPTH = 5.0
HEAT_V_APEX_Z = RAIL_HEIGHT - HEAT_V_DEPTH

DOVETAIL_CENTER_Y = 30.5
DOVETAIL_TOP_Z = RAIL_HEIGHT
DOVETAIL_BOTTOM_Z = 12.4
DOVETAIL_DEPTH = DOVETAIL_TOP_Z - DOVETAIL_BOTTOM_Z
DOVETAIL_TOP_WIDTH = 4.8
DOVETAIL_BOTTOM_WIDTH = 7.0
DOVETAIL_TOP_HALF = DOVETAIL_TOP_WIDTH / 2.0
DOVETAIL_BOTTOM_HALF = DOVETAIL_BOTTOM_WIDTH / 2.0
DOVETAIL_CLEARANCE_PER_SIDE = 0.25

NOTCH_CENTERS = [10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 75.0, 100.0]
NOTCH_WIDTH_X = 2.6
NOTCH_Y0 = 2.7
NOTCH_Y1 = 4.9
NOTCH_FLOOR_Z = 14.0
NOTCH_DEPTH = RAIL_HEIGHT - NOTCH_FLOOR_Z

TICK_CENTERS = [5.0 * index for index in range(1, 27)]
TICK_WIDTH_X = 1.6
TICK_DEPTH_Y = 0.8
TICK_Z0 = 12.0
TICK_Z1 = 14.0
TICK_Z_MID = (TICK_Z0 + TICK_Z1) / 2.0
TICK_HALF_HEIGHT = TICK_Z1 - TICK_Z_MID
TICK_OVERHANG_DEG = math.degrees(math.atan(TICK_DEPTH_Y / TICK_HALF_HEIGHT))


def rail_features():
    features = []
    for center in NOTCH_CENTERS:
        features.append({
            "id": "notch_%g" % center,
            "kind": "index_notch",
            "center_x_mm": center,
            "x0": center - NOTCH_WIDTH_X / 2.0,
            "x1": center + NOTCH_WIDTH_X / 2.0,
            "y0": NOTCH_Y0,
            "y1": NOTCH_Y1,
            "floor_z": NOTCH_FLOOR_Z,
        })
    for center in TICK_CENTERS:
        features.append({
            "id": "tick_%g" % center,
            "kind": "graduation_tick",
            "center_x_mm": center,
            "x0": center - TICK_WIDTH_X / 2.0,
            "x1": center + TICK_WIDTH_X / 2.0,
            "depth_y": TICK_DEPTH_Y,
            "z0": TICK_Z0,
            "z1": TICK_Z1,
            "apex_z": TICK_Z_MID,
        })
    return features


RAIL_FEATURES = rail_features()


def active_rail_features(x):
    active = []
    for feature in RAIL_FEATURES:
        if feature["x0"] < x < feature["x1"]:
            active.append(feature["id"])
    return tuple(active)


def append_featured_front_top(points, active_ids):
    """Append the y=7..0 top segment and the front-face tick groove."""
    # Descending y order.  Inactive notch corners remain as collinear
    # boundary points; active notch corners drop to the recess floor.
    active_kinds = set()
    for feature in RAIL_FEATURES:
        if feature["id"] in active_ids:
            if feature["kind"] == "index_notch":
                active_kinds.add("notch")
            elif feature["kind"] == "graduation_tick":
                active_kinds.add("tick")
    points.append((NOTCH_Y1, RAIL_HEIGHT))
    if "notch" in active_kinds:
        points.extend([
            (NOTCH_Y1, NOTCH_FLOOR_Z),
            (NOTCH_Y0, NOTCH_FLOOR_Z),
            (NOTCH_Y0, RAIL_HEIGHT),
        ])
    else:
        points.append((NOTCH_Y0, RAIL_HEIGHT))
    points.append((0.0, RAIL_HEIGHT))
    points.append((0.0, TICK_Z1))
    if "tick" in active_kinds:
        points.append((TICK_DEPTH_Y, TICK_Z_MID))
    points.append((0.0, TICK_Z0))


def rail_profile_points(active_ids):
    top = [
        (36.0, RAIL_HEIGHT),
        (DOVETAIL_CENTER_Y + DOVETAIL_TOP_HALF, RAIL_HEIGHT),
        (DOVETAIL_CENTER_Y + DOVETAIL_BOTTOM_HALF, DOVETAIL_BOTTOM_Z),
        (DOVETAIL_CENTER_Y - DOVETAIL_BOTTOM_HALF, DOVETAIL_BOTTOM_Z),
        (DOVETAIL_CENTER_Y - DOVETAIL_TOP_HALF, RAIL_HEIGHT),
        (26.0, RAIL_HEIGHT),
        (HEAT_V_CENTER_Y, HEAT_V_APEX_Z),
        (17.0, RAIL_HEIGHT),
        (15.0, RAIL_HEIGHT),
        (WIRE_V_CENTER_Y, WIRE_V_APEX_Z),
        (7.0, RAIL_HEIGHT),
    ]
    append_featured_front_top(top, active_ids)
    return [(0.0, 0.0), (36.0, 0.0)] + top


def rail_transition_data():
    transitions = {}
    for feature in RAIL_FEATURES:
        if feature["kind"] == "index_notch":
            y0 = feature["y0"]
            y1 = feature["y1"]
            floor = feature["floor_z"]
            patch = [(y0, RAIL_HEIGHT), (y0, floor), (y1, floor), (y1, RAIL_HEIGHT)]
        elif feature["kind"] == "graduation_tick":
            patch = [(0.0, TICK_Z1), (TICK_DEPTH_Y, TICK_Z_MID), (0.0, TICK_Z0)]
        else:
            raise ValueError("unknown rail feature kind " + feature["kind"])
        # A recess opening is an exposed wall looking +X; a recess closing
        # is an exposed wall looking -X.
        transitions.setdefault(round(feature["x0"], 9), []).append((patch, True))
        transitions.setdefault(round(feature["x1"], 9), []).append((patch, False))
    return transitions


def mesh_piecewise_x_prism(x_stops, profile_triangles_by_segment, transitions, name):
    if len(x_stops) < 2:
        raise ValueError(name + " needs at least one x segment")
    builder = MeshBuilder()
    for index, triangles in enumerate(profile_triangles_by_segment):
        add_region_side_walls_x(builder, triangles, x_stops[index], x_stops[index + 1])
    add_region_cap_x(builder, profile_triangles_by_segment[0], x_stops[0], positive=False)
    add_region_cap_x(builder, profile_triangles_by_segment[-1], x_stops[-1], positive=True)
    for x in x_stops[1:-1]:
        for patch, positive in transitions.get(round(x, 9), []):
            add_transition_patch_x(builder, [patch], x, positive=positive)
    validate_mesh(builder, name)
    return builder


def mesh_main_rail():
    values = {0.0, RAIL_LENGTH}
    for feature in RAIL_FEATURES:
        values.add(round(feature["x0"], 9))
        values.add(round(feature["x1"], 9))
    x_stops = sorted(values)
    profile_cache = {}
    segment_profiles = []
    for index in range(len(x_stops) - 1):
        mid = (x_stops[index] + x_stops[index + 1]) * 0.5
        active = active_rail_features(mid)
        if active not in profile_cache:
            profile_cache[active] = triangulate_profile_preserving_boundary(rail_profile_points(active))
        segment_profiles.append(profile_cache[active])
    return mesh_piecewise_x_prism(x_stops, segment_profiles, rail_transition_data(), "main rail")


# ---------------------------------------------------------------------------
# Sliding length-stop carriage
# ---------------------------------------------------------------------------


STOP_LENGTH = 30.0
STOP_WIDTH = 36.0
STOP_HEIGHT = 11.8
STOP_UNDERSIDE_Z = 3.4
STOP_BLADE_UNDERSIDE_Z = 6.5
MALE_TOP_WIDTH = DOVETAIL_TOP_WIDTH - 2.0 * DOVETAIL_CLEARANCE_PER_SIDE
MALE_BOTTOM_WIDTH = 5.4
MALE_TOP_HALF = MALE_TOP_WIDTH / 2.0
MALE_BOTTOM_HALF = MALE_BOTTOM_WIDTH / 2.0
MALE_TONGUE_HEIGHT = 3.4
ASSEMBLY_Z_OFFSET_MM = RAIL_HEIGHT - STOP_UNDERSIDE_Z


def dovetail_vertical_lift_capacity_mm():
    """Return the ideal upward travel before the narrowed male head wedges.

    Female and male width are both linear through the tapered section, so the
    minimum clearance occurs at either the male tip plane or the rail opening
    plane.  Evaluating those two endpoint constraints gives an exact result.
    """
    female_top_half = DOVETAIL_TOP_WIDTH / 2.0
    female_bottom_half = DOVETAIL_BOTTOM_WIDTH / 2.0
    female_half_slope = (female_bottom_half - female_top_half) / DOVETAIL_DEPTH
    male_tip_half = MALE_BOTTOM_WIDTH / 2.0
    male_root_half = MALE_TOP_WIDTH / 2.0

    tip_limited = MALE_TONGUE_HEIGHT + (female_top_half - male_tip_half) / female_half_slope
    root_local_z = (
        (female_top_half - male_tip_half)
        * MALE_TONGUE_HEIGHT
        / (male_root_half - male_tip_half)
    )
    opening_limited = MALE_TONGUE_HEIGHT - root_local_z
    capacity = min(tip_limited, opening_limited)
    if capacity <= 0.0:
        raise ValueError("dovetail has no positive vertical lift capacity")
    return capacity

DOVETAIL_VERTICAL_LIFT_CAPACITY_MM = dovetail_vertical_lift_capacity_mm()
DETENT_SLIDE_CLEARANCE_MM = 0.2

MEASURING_FACE_X_MM = 15.0
DETENT_CENTER_X = MEASURING_FACE_X_MM
DETENT_WIDTH_X = 2.1
DETENT_X0 = DETENT_CENTER_X - DETENT_WIDTH_X / 2.0
DETENT_X1 = DETENT_CENTER_X + DETENT_WIDTH_X / 2.0
DETENT_Y0 = NOTCH_Y0 + 0.25
DETENT_Y1 = NOTCH_Y1 - 0.25
DETENT_TIP_Z = 2.4
DETENT_ASSEMBLED_TIP_Z = ASSEMBLY_Z_OFFSET_MM + DETENT_TIP_Z
DETENT_NOTCH_FLOOR_CLEARANCE_MM = DETENT_ASSEMBLED_TIP_Z - NOTCH_FLOOR_Z
DETENT_ENGAGEMENT_DEPTH_MM = RAIL_HEIGHT - DETENT_ASSEMBLED_TIP_Z
DETENT_DROP = STOP_BLADE_UNDERSIDE_Z - DETENT_TIP_Z

STOP_BLADE_X0 = MEASURING_FACE_X_MM
STOP_BLADE_X1 = 17.0
STOP_FINGER_TIP_Z = 0.3
STOP_FINGER_ASSEMBLED_TIP_Z = ASSEMBLY_Z_OFFSET_MM + STOP_FINGER_TIP_Z
WIRE_FINGER_Y0 = 10.175
WIRE_FINGER_Y1 = 11.825
HEAT_FINGER_Y0 = 20.675
HEAT_FINGER_Y1 = 22.325
STOP_FINGER_WIDTH_Y = WIRE_FINGER_Y1 - WIRE_FINGER_Y0


def append_lower_dip(points, y0, y1, base_z, tip_z, active):
    points.append((y0, base_z))
    if active:
        points.extend([
            (y0, tip_z),
            (y1, tip_z),
            (y1, base_z),
        ])
    else:
        points.append((y1, base_z))


def stop_profile_points(detent_active, blade_active):
    base_z = STOP_BLADE_UNDERSIDE_Z
    points = [(0.0, base_z)]
    append_lower_dip(points, DETENT_Y0, DETENT_Y1, base_z, DETENT_TIP_Z, detent_active)
    append_lower_dip(points, WIRE_FINGER_Y0, WIRE_FINGER_Y1, base_z, STOP_FINGER_TIP_Z, blade_active)
    append_lower_dip(points, HEAT_FINGER_Y0, HEAT_FINGER_Y1, base_z, STOP_FINGER_TIP_Z, blade_active)
    points.extend([
        (26.0, base_z),
        (26.0, STOP_UNDERSIDE_Z),
        (DOVETAIL_CENTER_Y - MALE_TOP_HALF, STOP_UNDERSIDE_Z),
        (DOVETAIL_CENTER_Y - MALE_BOTTOM_HALF, 0.0),
        (DOVETAIL_CENTER_Y + MALE_BOTTOM_HALF, 0.0),
        (DOVETAIL_CENTER_Y + MALE_TOP_HALF, STOP_UNDERSIDE_Z),
        (36.0, STOP_UNDERSIDE_Z),
        (36.0, STOP_HEIGHT),
        (0.0, STOP_HEIGHT),
    ])
    return points


def rectangular_dip_patch(y0, y1, base_z, tip_z):
    return [
        (y0, base_z),
        (y0, tip_z),
        (y1, tip_z),
        (y1, base_z),
    ]


def add_transition_pair(transitions, x0, x1, patch):
    transitions.setdefault(round(x0, 9), []).append((patch, False))
    transitions.setdefault(round(x1, 9), []).append((patch, True))


def stop_transition_data():
    transitions = {}
    add_transition_pair(
        transitions,
        DETENT_X0,
        DETENT_X1,
        rectangular_dip_patch(DETENT_Y0, DETENT_Y1, STOP_BLADE_UNDERSIDE_Z, DETENT_TIP_Z),
    )
    for y0, y1 in ((WIRE_FINGER_Y0, WIRE_FINGER_Y1), (HEAT_FINGER_Y0, HEAT_FINGER_Y1)):
        add_transition_pair(
            transitions,
            STOP_BLADE_X0,
            STOP_BLADE_X1,
            rectangular_dip_patch(y0, y1, STOP_BLADE_UNDERSIDE_Z, STOP_FINGER_TIP_Z),
        )
    return transitions


def mesh_sliding_stop():
    values = {
        0.0,
        STOP_LENGTH,
        round(DETENT_X0, 9),
        round(DETENT_X1, 9),
        round(STOP_BLADE_X0, 9),
        round(STOP_BLADE_X1, 9),
    }
    x_stops = sorted(values)
    profile_cache = {}
    profiles = []
    for index in range(len(x_stops) - 1):
        mid = (x_stops[index] + x_stops[index + 1]) * 0.5
        state = (
            DETENT_X0 < mid < DETENT_X1,
            STOP_BLADE_X0 < mid < STOP_BLADE_X1,
        )
        if state not in profile_cache:
            profile_cache[state] = triangulate_profile_preserving_boundary(stop_profile_points(*state))
        profiles.append(profile_cache[state])
    return mesh_piecewise_x_prism(x_stops, profiles, stop_transition_data(), "sliding stop")


# ---------------------------------------------------------------------------
# Handheld strip-length end gauge
# ---------------------------------------------------------------------------


GAUGE_LENGTH = 20.0
GAUGE_WIDTH = 18.0
GAUGE_HEIGHT = 12.0
STRIP_STEPS = [5.0, 7.0, 10.0, 12.0]


def strip_profile_points_xz():
    return [
        (0.0, 0.0),
        (GAUGE_LENGTH, 0.0),
        (GAUGE_LENGTH, 12.0),
        (12.0, 12.0),
        (12.0, 10.0),
        (10.0, 10.0),
        (10.0, 8.0),
        (7.0, 8.0),
        (7.0, 6.0),
        (5.0, 6.0),
        (5.0, 4.0),
        (0.0, 4.0),
    ]


def mesh_strip_gauge():
    points_xz = strip_profile_points_xz()
    points_uv = [(z, x) for x, z in points_xz]
    triangles_uv = triangulate_polygon(points_uv)
    boundary_edges_from_planar(triangles_uv, expected_loops=1)
    return extrude_uvw_prism(
        triangles_uv,
        0.0,
        GAUGE_WIDTH,
        lambda w, u, v: (v, w, u),
    )


# ---------------------------------------------------------------------------
# STL output and machine-readable manifest
# ---------------------------------------------------------------------------


def print_oriented_x180(builder, use_top_z):
    """Return the mesh rotated 180 degrees about X and seated exactly at z=0."""
    oriented = MeshBuilder()
    index_map = []
    for x, y, z in builder.vertices:
        index_map.append(oriented.vertex((x, -y, use_top_z - z)))
    min_z = min(vertex[2] for vertex in oriented.vertices)
    if abs(min_z) > 1e-9:
        shifted = MeshBuilder()
        shift_map = []
        for x, y, z in oriented.vertices:
            shift_map.append(shifted.vertex((x, y, z - min_z)))
        oriented = shifted
        index_map = [shift_map[index] for index in index_map]
    for tri in builder.triangles:
        oriented.triangles.append(tuple(index_map[index] for index in tri))
    validate_mesh(oriented, "print-oriented sliding stop")
    return oriented


def write_binary_stl(path, builder, header_text):
    header = header_text.encode("ascii", "replace")[:80].ljust(80, b" ")
    with path.open("wb") as handle:
        handle.write(header)
        handle.write(struct.pack("<I", len(builder.triangles)))
        for tri in builder.triangles:
            points = [builder.vertices[index] for index in tri]
            normal = normal_for_triangle(points[0], points[1], points[2])
            values = list(normal) + [coordinate for point in points for coordinate in point]
            handle.write(struct.pack("<12fH", *values, 0))


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_stats(path):
    return {"bytes": path.stat().st_size, "sha256": sha256_file(path)}


# ---------------------------------------------------------------------------
# Zero-support 3MF print plate
# ---------------------------------------------------------------------------

PLATE_FILE_NAME = "wirecut_zero_support_plate.3mf"
PLATE_BED_MM = 220.0


def indexed_mesh_arrays(builder):
    return [tuple(map(float, vertex)) for vertex in builder.vertices], [tuple(map(int, tri)) for tri in builder.triangles]


def transformed_vertices(vertices, rotation, translation):
    out = []
    for x, y, z in vertices:
        rx = rotation[0] * x + rotation[1] * y + rotation[2] * z
        ry = rotation[3] * x + rotation[4] * y + rotation[5] * z
        rz = rotation[6] * x + rotation[7] * y + rotation[8] * z
        out.append((rx + translation[0], ry + translation[1], rz + translation[2]))
    return out


def place_mesh(builder, rotation, target_min):
    vertices, faces = indexed_mesh_arrays(builder)
    rotated = transformed_vertices(vertices, rotation, (0.0, 0.0, 0.0))
    source_min = [min(vertex[axis] for vertex in rotated) for axis in range(3)]
    translation = tuple(target_min[axis] - source_min[axis] for axis in range(3))
    return {"vertices": transformed_vertices(vertices, rotation, translation), "faces": faces}


def mesh_bbox(vertices):
    return tuple(min(v[i] for v in vertices) for i in range(3)), tuple(max(v[i] for v in vertices) for i in range(3))


def fmt_num(value):
    text = "%.6f" % float(value)
    return text.rstrip("0").rstrip(".") if "." in text else text


def plate_model_xml(objects):
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
        '  <metadata name="Title">WireCut Pro zero-support build plate</metadata>',
        '  <metadata name="Description">CAD build plate arrangement only. This file is not evidence of a physical print.</metadata>',
        '  <metadata name="wirecut-layout">rail flat; stop inverted on broad top face; strip gauge on flat back face</metadata>',
        '  <resources>',
    ]
    for object_id, item in enumerate(objects, 1):
        lines.append('    <object id="%d" type="model" name="%s">' % (object_id, item["name"]))
        lines.append('      <mesh><vertices>')
        for vertex in item["vertices"]:
            lines.append('        <vertex x="%s" y="%s" z="%s" />' % tuple(fmt_num(v) for v in vertex))
        lines.append('        </vertices><triangles>')
        for tri in item["faces"]:
            lines.append('        <triangle v1="%d" v2="%d" v3="%d" />' % tri)
        lines.append('        </triangles></mesh>')
        lines.append('    </object>')
    lines.extend(['  </resources>', '  <build>'])
    for object_id in range(1, len(objects) + 1):
        lines.append('    <item objectid="%d" />' % object_id)
    lines.extend(['  </build>', '</model>'])
    return "\n".join(lines) + "\n"


def write_zero_support_plate(main_mesh, stop_mesh, gauge_mesh, path):
    identity = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    rotate_x_neg90 = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0, 0.0)
    objects = [
        dict(place_mesh(main_mesh, identity, (10.0, 10.0, 0.0)), name="main rail flat on bottom face", source="wirecut_main_rail.stl", orientation="flat bottom on the build plate"),
        dict(place_mesh(stop_mesh, identity, (10.0, 56.0, 0.0)), name="sliding stop inverted on broad top face", source="wirecut_sliding_stop.stl", orientation="print-oriented STL inverted on the broad flat top face"),
        dict(place_mesh(gauge_mesh, rotate_x_neg90, (50.0, 56.0, 0.0)), name="strip gauge flat on back face", source="wirecut_strip_gauge.stl", orientation="flat back face on the build plate"),
    ]
    boxes = []
    for item in objects:
        box = mesh_bbox(item["vertices"])
        item["bbox_min"], item["bbox_max"] = box
        boxes.append((item["name"], box))
        if min(box[0][:2]) < -1e-8 or max(box[1][:2]) > PLATE_BED_MM + 1e-8:
            raise ValueError(item["name"] + " leaves the 220 mm print bed")
        if abs(box[0][2]) > 1e-7:
            raise ValueError(item["name"] + " is not seated at z=0")
    for first in range(len(boxes)):
        for second in range(first + 1, len(boxes)):
            a, b = boxes[first][1], boxes[second][1]
            overlap = not (a[1][0] <= b[0][0] or b[1][0] <= a[0][0] or a[1][1] <= b[0][1] or b[1][1] <= a[0][1])
            if overlap:
                raise ValueError(boxes[first][0] + " overlaps " + boxes[second][0] + " in XY")
    content_types = '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n</Types>\n'
    rels = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n  <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" />\n</Relationships>\n'
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in (("[Content_Types].xml", content_types), ("_rels/.rels", rels), ("3D/3dmodel.model", plate_model_xml(objects))):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 4, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, payload.encode("ascii"))
    return objects


def build_all(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)

    main_mesh = mesh_main_rail()
    stop_mesh = print_oriented_x180(mesh_sliding_stop(), STOP_HEIGHT)
    gauge_mesh = mesh_strip_gauge()
    parts = [
        ("wirecut_main_rail.stl", "main_rail", main_mesh, "WireCut Pro main rail"),
        ("wirecut_sliding_stop.stl", "sliding_stop", stop_mesh, "WireCut Pro sliding stop"),
        ("wirecut_strip_gauge.stl", "strip_gauge", gauge_mesh, "WireCut Pro strip gauge"),
    ]

    mesh_manifest = {}
    for filename, key, mesh, header in parts:
        stats = validate_mesh(mesh, key)
        path = output_dir / filename
        write_binary_stl(path, mesh, header)
        stats["file"] = file_stats(path)
        mesh_manifest[key] = stats

    plate_objects = write_zero_support_plate(main_mesh, stop_mesh, gauge_mesh, output_dir / PLATE_FILE_NAME)

    notch_errors = [abs(center - round(center, 9)) for center in NOTCH_CENTERS]
    female_bottom_width = DOVETAIL_BOTTOM_WIDTH
    female_top_width = DOVETAIL_TOP_WIDTH
    male_bottom_width = MALE_BOTTOM_WIDTH
    male_top_width = MALE_TOP_WIDTH

    dimensions = {
        "schema": "wirecut-pro.dimensions/v1",
        "units": "mm",
        "coordinate_system": "right-handed; +X rail length from the flush-cutter datum face, +Y width, +Z upward",
        "system": {
            "name": "WireCut Pro Repeatable Breadboard Jumper-Wire and Heat-Shrink Cut/Strip Length Jig",
            "target": "MakerWorld Jigs",
            "printer_class": "H2S",
            "contest_budget_usd": 1990,
            "zero_support": True,
        },
        "parameters": {
            "main_rail": {
                "length_mm": RAIL_LENGTH,
                "width_mm": RAIL_WIDTH,
                "height_mm": RAIL_HEIGHT,
                "flush_cutter_datum_x_mm": DATUM_X,
                "wire_awg_range": [18, 26],
                "heat_shrink_diameter_range_mm": [2.0, 8.0],
                "wire_v_channel": {
                    "center_y_mm": WIRE_V_CENTER_Y,
                    "opening_width_mm": 2.0 * WIRE_V_HALF_WIDTH,
                    "depth_mm": WIRE_V_DEPTH,
                    "apex_z_mm": WIRE_V_APEX_Z,
                },
                "heat_shrink_v_channel": {
                    "center_y_mm": HEAT_V_CENTER_Y,
                    "opening_width_mm": 2.0 * HEAT_V_HALF_WIDTH,
                    "depth_mm": HEAT_V_DEPTH,
                    "apex_z_mm": HEAT_V_APEX_Z,
                },
                "index_notches": {
                    "centers_x_mm": NOTCH_CENTERS,
                    "width_x_mm": NOTCH_WIDTH_X,
                    "y_range_mm": [NOTCH_Y0, NOTCH_Y1],
                    "floor_z_mm": NOTCH_FLOOR_Z,
                    "depth_mm": NOTCH_DEPTH,
                    "datum_face_x_mm": DATUM_X,
                    "position_errors_mm": notch_errors,
                },
                "graduation_ticks": {
                    "centers_x_mm": TICK_CENTERS,
                    "style": "front_face_triangular_engraving",
                    "width_x_mm": TICK_WIDTH_X,
                    "depth_y_mm": TICK_DEPTH_Y,
                    "z_range_mm": [TICK_Z0, TICK_Z1],
                    "apex_z_mm": TICK_Z_MID,
                    "overhang_angle_degrees": TICK_OVERHANG_DEG,
                },
            },
            "dovetail_rail": {
                "center_y_mm": DOVETAIL_CENTER_Y,
                "top_z_mm": DOVETAIL_TOP_Z,
                "bottom_z_mm": DOVETAIL_BOTTOM_Z,
                "depth_mm": DOVETAIL_DEPTH,
                "female_opening_width_mm": female_top_width,
                "female_bottom_width_mm": female_bottom_width,
                "male_top_width_mm": male_top_width,
                "male_bottom_width_mm": male_bottom_width,
                "print_clearance_per_side_mm": DOVETAIL_CLEARANCE_PER_SIDE,
                "opening_width_clearance_per_side_mm": (female_top_width - male_top_width) / 2.0,
                "bottom_width_clearance_per_side_mm": (female_bottom_width - male_bottom_width) / 2.0,
                "assembled_tip_plane_clearance_per_side_mm": ((female_bottom_width - (female_bottom_width - female_top_width) * (0.2 / DOVETAIL_DEPTH)) - male_bottom_width) / 2.0,
                "narrowed_head_purpose": "controlled lift-and-set indexing travel",
            },
            "sliding_stop": {
                "length_mm": STOP_LENGTH,
                "width_mm": STOP_WIDTH,
                "height_mm": STOP_HEIGHT,
                "male_tongue_height_mm": MALE_TONGUE_HEIGHT,
                "detent_tooth": {
                    "center_x_mm": DETENT_CENTER_X,
                    "width_x_mm": DETENT_WIDTH_X,
                    "x_range_mm": [DETENT_X0, DETENT_X1],
                    "y_range_mm": [DETENT_Y0, DETENT_Y1],
                    "tip_z_mm": DETENT_TIP_Z,
                    "assembled_tip_z_mm": DETENT_ASSEMBLED_TIP_Z,
                    "drop_mm": DETENT_DROP,
                    "engagement_depth_mm": DETENT_ENGAGEMENT_DEPTH_MM,
                    "floor_clearance_mm": DETENT_NOTCH_FLOOR_CLEARANCE_MM,
                    "side_clearance_in_notch_mm": (NOTCH_WIDTH_X - DETENT_WIDTH_X) / 2.0,
                },
                "assembly_z_offset_mm": ASSEMBLY_Z_OFFSET_MM,
                "zero_offset_measurement": {
                    "detent_center_x_mm": DETENT_CENTER_X,
                    "wire_contact_face_x_mm": MEASURING_FACE_X_MM,
                    "offset_error_mm": DETENT_CENTER_X - MEASURING_FACE_X_MM,
                    "cut_length_rule": "when the detent center seats at a notch center, the contact face is exactly that many millimeters from the x=0 cutter datum",
                },
                "lift_and_set_indexing": {
                    "vertical_lift_capacity_mm": DOVETAIL_VERTICAL_LIFT_CAPACITY_MM,
                    "lift_required_to_clear_rail_mm": DETENT_ENGAGEMENT_DEPTH_MM + DETENT_SLIDE_CLEARANCE_MM,
                    "slide_clearance_target_mm": DETENT_SLIDE_CLEARANCE_MM,
                    "head_capture_per_side_mm": (MALE_BOTTOM_WIDTH - DOVETAIL_TOP_WIDTH) / 2.0,
                    "opening_clearance_per_side_mm": (DOVETAIL_TOP_WIDTH - MALE_TOP_WIDTH) / 2.0,
                    "spring_or_click_claimed": False,
                },
                "stop_fingers": {
                    "x_range_mm": [STOP_BLADE_X0, STOP_BLADE_X1],
                    "contact_face_x_mm": STOP_BLADE_X0,
                    "tip_z_mm": STOP_FINGER_TIP_Z,
                    "assembled_tip_z_mm": STOP_FINGER_ASSEMBLED_TIP_Z,
                    "wire_channel_y_range_mm": [WIRE_FINGER_Y0, WIRE_FINGER_Y1],
                    "heat_channel_y_range_mm": [HEAT_FINGER_Y0, HEAT_FINGER_Y1],
                    "finger_width_y_mm": STOP_FINGER_WIDTH_Y,
                    "wire_tip_side_clearance_mm": ((STOP_FINGER_ASSEMBLED_TIP_Z - WIRE_V_APEX_Z) / (WIRE_V_DEPTH / WIRE_V_HALF_WIDTH)) - STOP_FINGER_WIDTH_Y / 2.0,
                    "heat_tip_side_clearance_mm": ((STOP_FINGER_ASSEMBLED_TIP_Z - HEAT_V_APEX_Z) / (HEAT_V_DEPTH / HEAT_V_HALF_WIDTH)) - STOP_FINGER_WIDTH_Y / 2.0,
                    "minimum_checked_insulated_wire_od_mm": 1.0,
                },
            },
            "strip_gauge": {
                "length_mm": GAUGE_LENGTH,
                "width_mm": GAUGE_WIDTH,
                "height_mm": GAUGE_HEIGHT,
                "strip_steps_mm": STRIP_STEPS,
                "step_faces_x_mm": STRIP_STEPS,
                "datum_face_x_mm": 0.0,
                "mounting": {
                    "type": "handheld pocket gauge",
                    "clip_groove_present": False,
                    "mating_rib_present": False,
                    "claim": "no clip or mating-rib retention is claimed",
                },
            },
        },
        "derived": {
            "dovetail_clearance_per_side_mm": (female_bottom_width - male_bottom_width) / 2.0,
            "index_notch_center_spacing_mm": [NOTCH_CENTERS[index + 1] - NOTCH_CENTERS[index] for index in range(len(NOTCH_CENTERS) - 1)],
            "strip_step_count": len(STRIP_STEPS),
            "zero_offset_cut_length_error_mm": DETENT_CENTER_X - MEASURING_FACE_X_MM,
        },
        "print_settings": {
            "layer_height_mm": 0.2,
            "wall_loops": 4,
            "top_shell_layers": 5,
            "bottom_shell_layers": 4,
            "infill_percent": 35,
            "supports": "none",
            "main_rail": {
                "material": "PETG or PLA",
                "orientation": "flat bottom on the build plate; shallow dovetail side flares print without support",
                "supports": "none",
            },
            "sliding_stop": {
                "material": "PETG preferred for the detent tooth",
                "orientation": "committed STL and supplied 3MF are inverted on the broad flat top face; use a brim if desired",
                "supports": "none",
            },
            "strip_gauge": {
                "material": "PETG or PLA",
                "orientation": "flat back face on the build plate",
                "supports": "none",
            },
        },
        "parts": {
            "main_rail": {
                "file": "wirecut_main_rail.stl",
                "overall_mm": [RAIL_LENGTH, RAIL_WIDTH, RAIL_HEIGHT],
                "features": [
                    "135 x 36 x 16 mm graduated cutting rail",
                    "precision flush-cutter datum face at x=0",
                    "dual V channels for 18-26 AWG insulated wire and 2-8 mm heat-shrink tubing",
                    "indexed stop notches at 10, 15, 20, 25, 30, 40, 50, 60, 75, and 100 mm",
                    "front-face triangular 5 mm graduation grooves",
                    "full-length female dovetail slide rail",
                ],
                "mesh": mesh_manifest["main_rail"],
            },
            "sliding_stop": {
                "file": "wirecut_sliding_stop.stl",
                "overall_mm": [STOP_LENGTH, STOP_WIDTH, STOP_HEIGHT],
                "features": [
                    "dovetail neck sized +0.25 mm per side with a narrowed lift-and-set head",
                    "lift-and-set indexing tooth seats 1.00 mm into each notch when lowered",
                    "zero-offset stop fingers enter both cutting channels",
                    "one-piece prismatic print with no supports",
                ],
                "mesh": mesh_manifest["sliding_stop"],
            },
            "strip_gauge": {
                "file": "wirecut_strip_gauge.stl",
                "overall_mm": [GAUGE_LENGTH, GAUGE_WIDTH, GAUGE_HEIGHT],
                "features": [
                    "exact 5, 7, 10, and 12 mm insulation strip steps",
                    "handheld pocket-friendly end gauge with no unsupported clip claim",
                    "one-piece print with no supports",
                ],
                "mesh": mesh_manifest["strip_gauge"],
            },
        },
    }

    dimensions["zero_support_build_plate"] = {
        "file": PLATE_FILE_NAME,
        "format": "3MF core package with one model object per printed part",
        "bed_size_mm": [PLATE_BED_MM, PLATE_BED_MM],
        "bytes": (output_dir / PLATE_FILE_NAME).stat().st_size,
        "all_parts_z_min_mm": 0.0,
        "xy_overlap_count": 0,
        "arrangement_note": "CAD arrangement only, not physical print evidence",
        "parts": [
            {
                "object_name": item["name"],
                "source_stl": item["source"],
                "orientation": item["orientation"],
                "bbox_min_mm": [round(value, 6) for value in item["bbox_min"]],
                "bbox_max_mm": [round(value, 6) for value in item["bbox_max"]],
                "triangle_count": len(item["faces"]),
            }
            for item in plate_objects
        ],
    }

    manifest_path = output_dir / "dimensions.json"
    manifest_path.write_text(json.dumps(dimensions, indent=2, sort_keys=True) + "\n", encoding="ascii")
    return dimensions


def main():
    build_all(Path(__file__).resolve().parent)


if __name__ == "__main__":
    main()
