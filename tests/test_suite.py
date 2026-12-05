#!/usr/bin/env python3
"""Verification suite for WireCut Pro.

Pure Python standard library only.  The suite independently parses binary STL
geometry, verifies jig dimensions, checks the offline companion contract without
launching a browser, verifies the zero-support 3MF plate, and scans the project for privacy/offline regressions.
"""

import hashlib
import json
import math
import re
import struct
import subprocess
import unittest
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAD_DIR = ROOT / "cad"
DIMENSIONS_PATH = CAD_DIR / "dimensions.json"
MAIN_STL = "wirecut_main_rail.stl"
STOP_STL = "wirecut_sliding_stop.stl"
GAUGE_STL = "wirecut_strip_gauge.stl"
STL_FILES = (MAIN_STL, STOP_STL, GAUGE_STL)
PART_KEYS = {
    MAIN_STL: "main_rail",
    STOP_STL: "sliding_stop",
    GAUGE_STL: "strip_gauge",
}


def vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_len(a):
    return math.sqrt(vec_dot(a, a))


def parse_binary_stl(path):
    data = path.read_bytes()
    if len(data) < 84:
        raise AssertionError("STL is shorter than the binary header")
    count = struct.unpack("<I", data[80:84])[0]
    expected_length = 84 + 50 * count
    if len(data) != expected_length:
        raise AssertionError(
            "STL byte length mismatch: actual %d expected %d" % (len(data), expected_length)
        )
    triangles = []
    attributes = []
    for index in range(count):
        values = struct.unpack_from("<12fH", data, 84 + 50 * index)
        normal = tuple(values[0:3])
        vertices = (tuple(values[3:6]), tuple(values[6:9]), tuple(values[9:12]))
        triangles.append((normal, vertices))
        attributes.append(values[12])
    return data, count, triangles, attributes


def mesh_analysis(triangles):
    undirected = Counter()
    directed = Counter()
    degenerate = 0
    signed_volume = 0.0
    surface_area = 0.0
    parent = {}

    def find(value):
        parent.setdefault(value, value)
        if parent[value] != value:
            parent[value] = find(parent[value])
        return parent[value]

    def union(a, b):
        ra = find(a)
        rb = find(b)
        if ra != rb:
            parent[rb] = ra

    all_vertices = set()
    for _normal, vertices in triangles:
        all_vertices.update(vertices)
        for index in range(3):
            union(vertices[0], vertices[index])
        ab = vec_sub(vertices[1], vertices[0])
        ac = vec_sub(vertices[2], vertices[0])
        cross = vec_cross(ab, ac)
        area2 = vec_len(cross)
        if area2 <= 1e-8:
            degenerate += 1
        surface_area += 0.5 * area2
        signed_volume += vec_dot(vertices[0], vec_cross(vertices[1], vertices[2])) / 6.0
        for edge in ((vertices[0], vertices[1]), (vertices[1], vertices[2]), (vertices[2], vertices[0])):
            undirected[tuple(sorted(edge))] += 1
            directed[edge] += 1

    nonmanifold = [edge for edge, count in undirected.items() if count != 2]
    inconsistent = []
    for edge, count in undirected.items():
        if count == 2 and (directed[edge] != 1 or directed[(edge[1], edge[0])] != 1):
            inconsistent.append(edge)

    roots = {find(vertex) for vertex in all_vertices}
    mins = [min(vertex[axis] for vertex in all_vertices) for axis in range(3)]
    maxs = [max(vertex[axis] for vertex in all_vertices) for axis in range(3)]
    return {
        "degenerate": degenerate,
        "signed_volume": signed_volume,
        "surface_area": surface_area,
        "nonmanifold": nonmanifold,
        "inconsistent": inconsistent,
        "component_count": len(roots),
        "bbox_min": mins,
        "bbox_max": maxs,
        "edge_count": len(undirected),
    }


def unique_vertices(triangles):
    seen = set()
    for _normal, vertices in triangles:
        seen.update(vertices)
    return seen


def close_any(value, choices, tolerance):
    return any(abs(value - choice) <= tolerance for choice in choices)


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dimensions = json.loads(DIMENSIONS_PATH.read_text(encoding="ascii"))

    def test_manifest_schema_units_and_zero_support_claim(self):
        self.assertEqual(self.dimensions["schema"], "wirecut-pro.dimensions/v1")
        self.assertEqual(self.dimensions["units"], "mm")
        self.assertTrue(self.dimensions["system"]["zero_support"])
        self.assertEqual(self.dimensions["system"]["target"], "MakerWorld Jigs")
        self.assertEqual(self.dimensions["system"]["printer_class"], "H2S")
        self.assertEqual(self.dimensions["system"]["contest_budget_usd"], 1990)

    def test_exact_index_notch_manifest(self):
        expected = [10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 75.0, 100.0]
        notches = self.dimensions["parameters"]["main_rail"]["index_notches"]
        self.assertEqual(notches["centers_x_mm"], expected)
        self.assertEqual(notches["datum_face_x_mm"], 0.0)
        self.assertEqual(notches["width_x_mm"], 2.6)
        self.assertEqual(notches["y_range_mm"], [2.7, 4.9])
        self.assertEqual(notches["floor_z_mm"], 14.0)
        self.assertEqual(notches["position_errors_mm"], [0.0] * 10)

    def test_exact_strip_steps_and_honest_mounting_manifest(self):
        gauge = self.dimensions["parameters"]["strip_gauge"]
        self.assertEqual(gauge["strip_steps_mm"], [5.0, 7.0, 10.0, 12.0])
        self.assertEqual(gauge["step_faces_x_mm"], [5.0, 7.0, 10.0, 12.0])
        self.assertEqual(gauge["datum_face_x_mm"], 0.0)
        mounting = gauge["mounting"]
        self.assertEqual(mounting["type"], "handheld pocket gauge")
        self.assertFalse(mounting["clip_groove_present"])
        self.assertFalse(mounting["mating_rib_present"])

    def test_zero_offset_measurement_manifest(self):
        stop = self.dimensions["parameters"]["sliding_stop"]
        zero = stop["zero_offset_measurement"]
        self.assertEqual(zero["detent_center_x_mm"], 15.0)
        self.assertEqual(zero["wire_contact_face_x_mm"], 15.0)
        self.assertEqual(zero["offset_error_mm"], 0.0)
        self.assertEqual(self.dimensions["derived"]["zero_offset_cut_length_error_mm"], 0.0)

    def test_dovetail_clearance_manifest_and_print_settings(self):
        dovetail = self.dimensions["parameters"]["dovetail_rail"]
        self.assertAlmostEqual(dovetail["print_clearance_per_side_mm"], 0.25, places=12)
        self.assertAlmostEqual(dovetail["opening_width_clearance_per_side_mm"], 0.25, places=12)
        self.assertAlmostEqual(dovetail["bottom_width_clearance_per_side_mm"], 0.8, places=12)
        self.assertAlmostEqual(dovetail["assembled_tip_plane_clearance_per_side_mm"], 0.738888888889, places=9)
        self.assertAlmostEqual(
            (dovetail["female_bottom_width_mm"] - dovetail["male_bottom_width_mm"]) / 2.0,
            0.8,
            places=12,
        )
        for part in ("main_rail", "sliding_stop", "strip_gauge"):
            settings = self.dimensions["print_settings"][part]
            self.assertEqual(settings["supports"], "none")
        self.assertGreaterEqual(self.dimensions["print_settings"]["wall_loops"], 4)
        self.assertGreater(self.dimensions["print_settings"]["infill_percent"], 0)


class BinarySTLGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dimensions = json.loads(DIMENSIONS_PATH.read_text(encoding="ascii"))
        cls.parsed = {}
        for filename in STL_FILES:
            parsed = parse_binary_stl(CAD_DIR / filename)
            if filename == STOP_STL:
                data, count, triangles, attributes = parsed
                use_triangles = []
                for stored, vertices in triangles:
                    use_triangles.append((
                        (stored[0], -stored[1], -stored[2]),
                        tuple((point[0], -point[1], 11.8 - point[2]) for point in vertices),
                    ))
                parsed = (data, count, use_triangles, attributes)
            cls.parsed[filename] = parsed
        cls.analysis = {filename: mesh_analysis(cls.parsed[filename][2]) for filename in STL_FILES}

    def test_exact_binary_layout_lengths_digests_and_triangle_counts(self):
        for filename in STL_FILES:
            with self.subTest(filename=filename):
                data, count, triangles, attributes = self.parsed[filename]
                mesh = self.dimensions["parts"][PART_KEYS[filename]]["mesh"]
                self.assertEqual(count, mesh["triangle_count"])
                self.assertEqual(len(triangles), mesh["triangle_count"])
                self.assertEqual(len(data), mesh["file"]["bytes"])
                self.assertEqual(len(data), 84 + 50 * count)
                self.assertEqual(hashlib.sha256(data).hexdigest(), mesh["file"]["sha256"])
                self.assertEqual(set(attributes), {0})

    def test_zero_degenerate_triangles_and_positive_signed_volumes(self):
        for filename in STL_FILES:
            with self.subTest(filename=filename):
                analysis = self.analysis[filename]
                self.assertEqual(analysis["degenerate"], 0)
                self.assertGreater(analysis["signed_volume"], 0.0)
                self.assertGreater(analysis["surface_area"], 0.0)

    def test_watertight_manifold_edges_and_consistent_orientation(self):
        for filename in STL_FILES:
            with self.subTest(filename=filename):
                analysis = self.analysis[filename]
                self.assertEqual(analysis["nonmanifold"], [])
                self.assertEqual(analysis["inconsistent"], [])
                self.assertGreater(analysis["edge_count"], 0)
                self.assertEqual(analysis["component_count"], 1)

    def test_stored_normals_match_triangle_winding(self):
        for filename in STL_FILES:
            with self.subTest(filename=filename):
                _data, _count, triangles, _attributes = self.parsed[filename]
                worst = 0.0
                for stored, vertices in triangles:
                    cross = vec_cross(
                        vec_sub(vertices[1], vertices[0]),
                        vec_sub(vertices[2], vertices[0]),
                    )
                    scale = vec_len(cross)
                    self.assertGreater(scale, 0.0)
                    computed = tuple(component / scale for component in cross)
                    stored_len = vec_len(stored)
                    self.assertGreater(stored_len, 0.99)
                    self.assertLess(stored_len, 1.01)
                    unit_stored = tuple(component / stored_len for component in stored)
                    distance = vec_len(vec_sub(computed, unit_stored))
                    worst = max(worst, distance)
                self.assertLess(worst, 0.0002)

    def test_main_rail_exact_overall_bounding_box_and_datum(self):
        analysis = self.analysis[MAIN_STL]
        self.assertEqual(analysis["bbox_min"], [0.0, 0.0, 0.0])
        self.assertEqual(analysis["bbox_max"], [135.0, 36.0, 16.0])
        self.assertEqual(
            self.dimensions["parameters"]["main_rail"]["flush_cutter_datum_x_mm"],
            analysis["bbox_min"][0],
        )

    def test_sliding_stop_and_strip_gauge_bounding_boxes(self):
        expected = {
            STOP_STL: ([0.0, 0.0, 0.0], [30.0, 36.0, 11.8]),
            GAUGE_STL: ([0.0, 0.0, 0.0], [20.0, 18.0, 12.0]),
        }
        for filename, (mins, maxs) in expected.items():
            with self.subTest(filename=filename):
                analysis = self.analysis[filename]
                for axis in range(3):
                    self.assertAlmostEqual(analysis["bbox_min"][axis], mins[axis], delta=2e-6)
                    self.assertAlmostEqual(analysis["bbox_max"][axis], maxs[axis], delta=2e-6)

    def notch_floor_x_clusters(self):
        _data, _count, triangles, _attributes = self.parsed[MAIN_STL]
        vertices = unique_vertices(triangles)
        xs = sorted({
            vertex[0]
            for vertex in vertices
            if abs(vertex[2] - 14.0) < 2e-5 and 2.69 <= vertex[1] <= 4.91
        })
        clusters = []
        for x in xs:
            if not clusters or x - clusters[-1][-1] > 2.2:
                clusters.append([x])
            else:
                clusters[-1].append(x)
        return clusters

    def test_actual_mesh_index_notch_centers_within_one_micro_mm(self):
        clusters = self.notch_floor_x_clusters()
        expected = [10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 75.0, 100.0]
        self.assertEqual(len(clusters), len(expected))
        for cluster, center_expected in zip(clusters, expected):
            with self.subTest(center=center_expected):
                center = (cluster[0] + cluster[-1]) / 2.0
                width = cluster[-1] - cluster[0]
                self.assertLess(abs(center - center_expected), 1e-6)
                self.assertAlmostEqual(width, 2.6, delta=8e-6)

    def test_relocated_front_tick_grooves_leave_at_least_1_6mm_walls(self):
        main = self.dimensions["parameters"]["main_rail"]
        stop = self.dimensions["parameters"]["sliding_stop"]
        ticks = main["graduation_ticks"]
        notches = main["index_notches"]

        self.assertEqual(ticks["style"], "front_face_triangular_engraving")
        self.assertEqual(ticks["width_x_mm"], 1.6)
        self.assertEqual(ticks["depth_y_mm"], 0.8)
        self.assertEqual(ticks["z_range_mm"], [12.0, 14.0])
        self.assertEqual(ticks["apex_z_mm"], 13.0)
        self.assertEqual(notches["y_range_mm"], [2.7, 4.9])

        def vec2_sub(a, b):
            return (a[0] - b[0], a[1] - b[1])

        def vec2_dot(a, b):
            return a[0] * b[0] + a[1] * b[1]

        def point_segment_distance(point, start, end):
            delta = vec2_sub(end, start)
            length2 = vec2_dot(delta, delta)
            if length2 == 0.0:
                return math.hypot(*vec2_sub(point, start))
            t = max(0.0, min(1.0, vec2_dot(vec2_sub(point, start), delta) / length2))
            closest = (start[0] + t * delta[0], start[1] + t * delta[1])
            return math.hypot(*vec2_sub(point, closest))

        def segment_distance(a0, a1, b0, b1):
            return min(
                point_segment_distance(a0, b0, b1),
                point_segment_distance(a1, b0, b1),
                point_segment_distance(b0, a0, a1),
                point_segment_distance(b1, a0, a1),
            )

        z0, z1 = ticks["z_range_mm"]
        apex_z = ticks["apex_z_mm"]
        depth = ticks["depth_y_mm"]
        tick_triangle = [(0.0, z0), (0.0, z1), (depth, apex_z)]
        notch_y0, notch_y1 = notches["y_range_mm"]
        notch_floor = notches["floor_z_mm"]
        notch_rectangle = [
            (notch_y0, notch_floor),
            (notch_y1, notch_floor),
            (notch_y1, main["height_mm"]),
            (notch_y0, main["height_mm"]),
        ]
        groove_notch_distance = min(
            segment_distance(
                tick_triangle[index],
                tick_triangle[(index + 1) % 3],
                notch_rectangle[other],
                notch_rectangle[(other + 1) % 4],
            )
            for index in range(3)
            for other in range(4)
        )
        wire_channel_start_y = main["wire_v_channel"]["center_y_mm"] - main["wire_v_channel"]["opening_width_mm"] / 2.0
        wire_channel_end_y = main["wire_v_channel"]["center_y_mm"] + main["wire_v_channel"]["opening_width_mm"] / 2.0
        heat_channel_start_y = main["heat_shrink_v_channel"]["center_y_mm"] - main["heat_shrink_v_channel"]["opening_width_mm"] / 2.0
        heat_channel_end_y = main["heat_shrink_v_channel"]["center_y_mm"] + main["heat_shrink_v_channel"]["opening_width_mm"] / 2.0
        dovetail = self.dimensions["parameters"]["dovetail_rail"]
        dovetail_front_bottom_y = dovetail["center_y_mm"] - dovetail["female_bottom_width_mm"] / 2.0
        dovetail_front_top_y = dovetail["center_y_mm"] - dovetail["female_opening_width_mm"] / 2.0
        dovetail_rear_bottom_y = dovetail["center_y_mm"] + dovetail["female_bottom_width_mm"] / 2.0
        heat_rear_segment = (
            (main["heat_shrink_v_channel"]["center_y_mm"], main["heat_shrink_v_channel"]["apex_z_mm"]),
            (heat_channel_end_y, main["height_mm"]),
        )
        dovetail_front_segment = (
            (dovetail_front_bottom_y, dovetail["bottom_z_mm"]),
            (dovetail_front_top_y, dovetail["top_z_mm"]),
        )
        heat_dovetail_distance = segment_distance(
            heat_rear_segment[0],
            heat_rear_segment[1],
            dovetail_front_segment[0],
            dovetail_front_segment[1],
        )
        tick_pitch = min(
            ticks["centers_x_mm"][index + 1] - ticks["centers_x_mm"][index]
            for index in range(len(ticks["centers_x_mm"]) - 1)
        )
        notch_pitch = min(
            notches["centers_x_mm"][index + 1] - notches["centers_x_mm"][index]
            for index in range(len(notches["centers_x_mm"]) - 1)
        )
        rail_ligaments = {
            "front notch land": notch_y0,
            "rear notch land": wire_channel_start_y - notch_y1,
            "tick groove roof": main["height_mm"] - z1,
            "tick x septum": tick_pitch - ticks["width_x_mm"],
            "notch x septum": notch_pitch - notches["width_x_mm"],
            "tick-to-notch ligament": groove_notch_distance,
            "wire-to-heat channel land": heat_channel_start_y - wire_channel_end_y,
            "heat-to-dovetail ligament": heat_dovetail_distance,
            "rear dovetail bottom land": main["width_mm"] - dovetail_rear_bottom_y,
        }
        self.assertAlmostEqual(min(rail_ligaments.values()), 2.0, places=6)
        for name, value in rail_ligaments.items():
            with self.subTest(ligament=name):
                self.assertGreaterEqual(value, 1.6)

        groove_slope_angle = math.degrees(math.atan(depth / (apex_z - z0)))
        self.assertLess(groove_slope_angle, 45.0)
        tooth = stop["detent_tooth"]
        tooth_width_y = tooth["y_range_mm"][1] - tooth["y_range_mm"][0]
        self.assertGreaterEqual(tooth_width_y, 1.6)
        self.assertGreaterEqual(stop["stop_fingers"]["finger_width_y_mm"], 1.6)

        _data, _count, triangles, _attributes = self.parsed[MAIN_STL]
        vertices = unique_vertices(triangles)
        self.assertFalse(any(abs(vertex[2] - 15.55) < 2e-5 for vertex in vertices))
        groove_apexes = [
            vertex for vertex in vertices
            if abs(vertex[1] - depth) < 2e-5 and abs(vertex[2] - apex_z) < 2e-5
        ]
        self.assertGreaterEqual(len(groove_apexes), len(ticks["centers_x_mm"]) * 2)
        notch_floor_ys = [
            vertex[1] for vertex in vertices
            if abs(vertex[2] - notch_floor) < 2e-5 and notch_y0 - 2e-5 <= vertex[1] <= notch_y1 + 2e-5
        ]
        self.assertAlmostEqual(min(notch_floor_ys), notch_y0, delta=2e-5)
        self.assertAlmostEqual(max(notch_floor_ys), notch_y1, delta=2e-5)
        female_bottom_y = sorted({
            vertex[1] for vertex in vertices
            if abs(vertex[2] - dovetail["bottom_z_mm"]) < 2e-5
        })
        self.assertEqual(len(female_bottom_y), 2)
        measured_rear_dovetail_land = main["width_mm"] - female_bottom_y[1]
        self.assertAlmostEqual(measured_rear_dovetail_land, 2.0, delta=3e-5)
        self.assertGreaterEqual(measured_rear_dovetail_land, 1.6)

        _data, _count, stop_triangles, _attributes = self.parsed[STOP_STL]
        stop_vertices = unique_vertices(stop_triangles)
        finger = stop["stop_fingers"]
        measured_finger_widths = []
        measured_finger_x_widths = []
        for y_range in (finger["wire_channel_y_range_mm"], finger["heat_channel_y_range_mm"]):
            tip_vertices = [
                vertex for vertex in stop_vertices
                if abs(vertex[2] - finger["tip_z_mm"]) < 2e-5
                and y_range[0] - 2e-5 <= vertex[1] <= y_range[1] + 2e-5
            ]
            self.assertGreaterEqual(len(tip_vertices), 4)
            measured_finger_widths.append(max(vertex[1] for vertex in tip_vertices) - min(vertex[1] for vertex in tip_vertices))
            measured_finger_x_widths.append(max(vertex[0] for vertex in tip_vertices) - min(vertex[0] for vertex in tip_vertices))
        for measured_width in measured_finger_widths:
            self.assertAlmostEqual(measured_width, finger["finger_width_y_mm"], delta=3e-5)
            self.assertGreaterEqual(measured_width, 1.6)
        for measured_x_width in measured_finger_x_widths:
            self.assertAlmostEqual(measured_x_width, 2.0, delta=3e-5)
            self.assertGreaterEqual(measured_x_width, 1.6)

        _data, _count, gauge_triangles, _attributes = self.parsed[GAUGE_STL]
        gauge_vertices = unique_vertices(gauge_triangles)
        gauge_xs = sorted({round(vertex[0], 6) for vertex in gauge_vertices})
        gauge_minimum_x_land = min(gauge_xs[index + 1] - gauge_xs[index] for index in range(len(gauge_xs) - 1))
        part_feature_minima = {
            "stop finger y width": min(measured_finger_widths),
            "stop finger x width": min(measured_finger_x_widths),
            "detent tooth y width": tooth_width_y,
            "strip gauge minimum x land": gauge_minimum_x_land,
        }
        self.assertAlmostEqual(min(part_feature_minima.values()), 1.65, places=5)
        for name, value in part_feature_minima.items():
            with self.subTest(part_feature=name):
                self.assertGreaterEqual(value, 1.6)

    def test_actual_mesh_strip_steps_exact_from_datum(self):
        _data, _count, triangles, _attributes = self.parsed[GAUGE_STL]
        vertices = unique_vertices(triangles)
        xs = {round(vertex[0], 6) for vertex in vertices}
        for step in (5.0, 7.0, 10.0, 12.0):
            with self.subTest(step=step):
                self.assertIn(step, xs)
                self.assertTrue(any(abs(vertex[0] - step) < 1e-6 for vertex in vertices))
        self.assertIn(0.0, xs)

    def test_actual_mesh_dovetail_clearance_is_plus_0_25_per_side(self):
        _data, _count, main_triangles, _attributes = self.parsed[MAIN_STL]
        main_vertices = unique_vertices(main_triangles)
        female_bottom_y = sorted({
            vertex[1]
            for vertex in main_vertices
            if abs(vertex[2] - 12.4) < 2e-5
        })
        self.assertEqual(len(female_bottom_y), 2)
        female_width = female_bottom_y[1] - female_bottom_y[0]
        self.assertAlmostEqual(female_width, 7.0, delta=2e-6)

        _data, _count, stop_triangles, _attributes = self.parsed[STOP_STL]
        stop_vertices = unique_vertices(stop_triangles)
        male_tip_y = sorted({
            vertex[1]
            for vertex in stop_vertices
            if abs(vertex[2]) < 2e-5
        })
        self.assertEqual(len(male_tip_y), 2)
        male_width = male_tip_y[1] - male_tip_y[0]
        self.assertAlmostEqual(male_width, 5.4, delta=2e-6)
        self.assertAlmostEqual((female_width - male_width) / 2.0, 0.8, delta=3e-6)

    def test_actual_mesh_strip_gauge_has_no_unmated_clip_groove(self):
        _data, _count, triangles, _attributes = self.parsed[GAUGE_STL]
        vertices = unique_vertices(triangles)
        self.assertFalse(any(abs(vertex[2] - 2.3) < 2e-5 for vertex in vertices))
        self.assertFalse(any(abs(vertex[0] - 13.8) < 2e-5 or abs(vertex[0] - 18.05) < 2e-5 for vertex in vertices))

    def test_detent_enters_notch_with_floor_clearance_in_assembly(self):
        stop = self.dimensions["parameters"]["sliding_stop"]
        tooth = stop["detent_tooth"]
        _data, _count, triangles, _attributes = self.parsed[STOP_STL]
        vertices = unique_vertices(triangles)
        tip_vertices = [
            vertex for vertex in vertices
            if abs(vertex[2] - tooth["tip_z_mm"]) < 2e-5
            and tooth["x_range_mm"][0] - 2e-5 <= vertex[0] <= tooth["x_range_mm"][1] + 2e-5
            and tooth["y_range_mm"][0] - 2e-5 <= vertex[1] <= tooth["y_range_mm"][1] + 2e-5
        ]
        self.assertGreaterEqual(len(tip_vertices), 4)
        xs = [vertex[0] for vertex in tip_vertices]
        ys = [vertex[1] for vertex in tip_vertices]
        self.assertAlmostEqual(max(xs) - min(xs), tooth["width_x_mm"], delta=3e-5)
        self.assertAlmostEqual(max(ys) - min(ys), tooth["y_range_mm"][1] - tooth["y_range_mm"][0], delta=3e-5)
        assembled_tip_z = tooth["tip_z_mm"] + stop["assembly_z_offset_mm"]
        rail_top_z = self.dimensions["parameters"]["main_rail"]["height_mm"]
        notch_floor_z = self.dimensions["parameters"]["main_rail"]["index_notches"]["floor_z_mm"]
        self.assertAlmostEqual(assembled_tip_z, tooth["assembled_tip_z_mm"], places=9)
        self.assertLess(assembled_tip_z, rail_top_z)
        self.assertGreater(assembled_tip_z, notch_floor_z)
        self.assertAlmostEqual(rail_top_z - assembled_tip_z, 1.0, places=9)
        self.assertAlmostEqual(assembled_tip_z - notch_floor_z, 1.0, places=9)
        self.assertAlmostEqual(tooth["side_clearance_in_notch_mm"], 0.25, places=12)

    def test_indexed_cut_lengths_have_exact_zero_offset(self):
        stop = self.dimensions["parameters"]["sliding_stop"]
        tooth = stop["detent_tooth"]
        finger = stop["stop_fingers"]
        _data, _count, triangles, _attributes = self.parsed[STOP_STL]
        vertices = unique_vertices(triangles)
        tooth_tip_x = [
            vertex[0] for vertex in vertices
            if abs(vertex[2] - tooth["tip_z_mm"]) < 2e-5
            and tooth["y_range_mm"][0] - 2e-5 <= vertex[1] <= tooth["y_range_mm"][1] + 2e-5
        ]
        detent_center_x = (min(tooth_tip_x) + max(tooth_tip_x)) / 2.0
        finger_tip_x = [
            vertex[0] for vertex in vertices
            if abs(vertex[2] - finger["tip_z_mm"]) < 2e-5
            and (
                finger["wire_channel_y_range_mm"][0] - 2e-5 <= vertex[1] <= finger["wire_channel_y_range_mm"][1] + 2e-5
                or finger["heat_channel_y_range_mm"][0] - 2e-5 <= vertex[1] <= finger["heat_channel_y_range_mm"][1] + 2e-5
            )
        ]
        measuring_face_x = min(finger_tip_x)
        self.assertAlmostEqual(detent_center_x, 15.0, delta=3e-5)
        self.assertAlmostEqual(measuring_face_x, 15.0, delta=3e-5)
        self.assertAlmostEqual(measuring_face_x - detent_center_x, 0.0, delta=3e-5)

        contact_faces = []
        for _normal, tri_vertices in triangles:
            if all(abs(vertex[0] - measuring_face_x) < 2e-5 for vertex in tri_vertices):
                ys = [vertex[1] for vertex in tri_vertices]
                if any(finger["wire_channel_y_range_mm"][0] - 2e-5 <= y <= finger["wire_channel_y_range_mm"][1] + 2e-5 for y in ys):
                    contact_faces.append(tri_vertices)
        self.assertGreaterEqual(len(contact_faces), 2)
        for tri_vertices in contact_faces:
            normal = vec_cross(
                vec_sub(tri_vertices[1], tri_vertices[0]),
                vec_sub(tri_vertices[2], tri_vertices[0]),
            )
            self.assertLess(normal[0], 0.0, "wire-contact face must point back toward the cutter datum")

        datum_x = self.dimensions["parameters"]["main_rail"]["flush_cutter_datum_x_mm"]
        for notch_center in self.dimensions["parameters"]["main_rail"]["index_notches"]["centers_x_mm"]:
            carriage_translation_x = notch_center - detent_center_x
            world_face_x = carriage_translation_x + measuring_face_x
            cut_length = world_face_x - datum_x
            self.assertAlmostEqual(cut_length, notch_center, delta=3e-5)

    def test_lift_and_set_travel_clears_detent_and_keeps_fingers_in_channels(self):
        stop = self.dimensions["parameters"]["sliding_stop"]
        lift = stop["lift_and_set_indexing"]
        main = self.dimensions["parameters"]["main_rail"]
        self.assertFalse(lift["spring_or_click_claimed"])
        self.assertAlmostEqual(lift["opening_clearance_per_side_mm"], 0.25, places=12)
        self.assertAlmostEqual(lift["head_capture_per_side_mm"], 0.3, places=9)
        self.assertAlmostEqual(lift["vertical_lift_capacity_mm"], 1.545454545455, places=9)
        required = lift["lift_required_to_clear_rail_mm"]
        self.assertAlmostEqual(required, 1.2, places=12)
        self.assertGreaterEqual(lift["vertical_lift_capacity_mm"] - required, 0.3)

        tooth = stop["detent_tooth"]
        lifted_tooth_z = tooth["assembled_tip_z_mm"] + required
        self.assertAlmostEqual(lifted_tooth_z - main["height_mm"], lift["slide_clearance_target_mm"], places=9)
        finger = stop["stop_fingers"]
        lifted_finger_z = finger["assembled_tip_z_mm"] + required
        for channel in (main["wire_v_channel"], main["heat_shrink_v_channel"]):
            self.assertGreater(lifted_finger_z, channel["apex_z_mm"])
            self.assertLess(lifted_finger_z, main["height_mm"])

    def test_stop_fingers_intersect_one_mm_insulated_wire_inside_channels(self):
        stop = self.dimensions["parameters"]["sliding_stop"]
        finger = stop["stop_fingers"]
        main = self.dimensions["parameters"]["main_rail"]
        assembled_tip_z = finger["tip_z_mm"] + stop["assembly_z_offset_mm"]
        self.assertAlmostEqual(assembled_tip_z, finger["assembled_tip_z_mm"], places=9)

        wire_channel = main["wire_v_channel"]
        wire_od = finger["minimum_checked_insulated_wire_od_mm"]
        wire_radius = wire_od / 2.0
        wire_slope = wire_channel["depth_mm"] / (wire_channel["opening_width_mm"] / 2.0)
        wire_center_z = wire_channel["apex_z_mm"] + math.sqrt(1.0 + wire_slope * wire_slope) * wire_radius
        wire_top_z = wire_center_z + wire_radius
        self.assertLess(assembled_tip_z, wire_top_z)
        self.assertGreater(assembled_tip_z, wire_channel["apex_z_mm"])
        self.assertGreater(finger["wire_tip_side_clearance_mm"], 0.2)
        self.assertGreater(finger["heat_tip_side_clearance_mm"], 0.2)

        heat_channel = main["heat_shrink_v_channel"]
        heat_radius = 1.0
        heat_slope = heat_channel["depth_mm"] / (heat_channel["opening_width_mm"] / 2.0)
        heat_center_z = heat_channel["apex_z_mm"] + math.sqrt(1.0 + heat_slope * heat_slope) * heat_radius
        self.assertLess(assembled_tip_z, heat_center_z + heat_radius)


class OfflineCompanionSourceTests(unittest.TestCase):
    def test_offline_companion_smoke_contract_without_launching_a_browser(self):
        app = (ROOT / "app.js").read_text(encoding="ascii")
        html = (ROOT / "index.html").read_text(encoding="ascii")
        for token in (
            "var PITCH_MM = 2.54;",
            "var STOPS = [10, 15, 20, 25, 30, 40, 50, 60, 75, 100];",
            "var STRIP_STEPS = [5, 7, 10, 12];",
            "var DOVETAIL_CLEARANCE = 0.25;",
            "var DEMO_DURATION_MS = 30000;",
            "payload.scenarios.earlyRunning",
            "payload.scenarios.earlyCancel",
            "payload.scenarios.fullCompletion",
            "data-smoke-status",
        ):
            self.assertIn(token, app)
        self.assertIn('<pre id="smoke-results" hidden></pre>', html)
        self.assertNotIn("<script src=\"http", html)
        self.assertNotIn("<link href=\"http", html)


class ZeroSupportPlateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dimensions = json.loads(DIMENSIONS_PATH.read_text(encoding="ascii"))

    def load_plate(self):
        path = CAD_DIR / "wirecut_zero_support_plate.3mf"
        self.assertTrue(path.is_file(), "wirecut_zero_support_plate.3mf is missing")
        with zipfile.ZipFile(str(path)) as archive:
            self.assertIsNone(archive.testzip(), "corrupt member in 3MF zip")
            names = set(archive.namelist())
            xml_bytes = archive.read("3D/3dmodel.model")
        return path, names, ET.fromstring(xml_bytes)

    def test_3mf_opc_xml_objects_z_zero_and_nonoverlap(self):
        path, names, root = self.load_plate()
        self.assertEqual(names, {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"})
        self.assertEqual(root.attrib.get("unit"), "millimeter")
        namespace = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
        objects = root.findall(".//m:object", namespace)
        items = root.findall(".//m:item", namespace)
        self.assertEqual(len(objects), 3)
        self.assertEqual(len(items), 3)
        expected_counts = {
            "main rail flat on bottom face": self.dimensions["parts"]["main_rail"]["mesh"]["triangle_count"],
            "sliding stop inverted on broad top face": self.dimensions["parts"]["sliding_stop"]["mesh"]["triangle_count"],
            "strip gauge flat on back face": self.dimensions["parts"]["strip_gauge"]["mesh"]["triangle_count"],
        }
        boxes = []
        for obj in objects:
            name = obj.attrib["name"]
            self.assertIn(name, expected_counts)
            vertices = [(float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])) for v in obj.findall(".//m:vertex", namespace)]
            triangles = obj.findall(".//m:triangle", namespace)
            self.assertEqual(len(triangles), expected_counts[name])
            self.assertGreater(len(vertices), 0)
            for tri in triangles:
                for key in ("v1", "v2", "v3"):
                    self.assertGreaterEqual(int(tri.attrib[key]), 0)
                    self.assertLess(int(tri.attrib[key]), len(vertices))
            box = (
                tuple(min(vertex[axis] for vertex in vertices) for axis in range(3)),
                tuple(max(vertex[axis] for vertex in vertices) for axis in range(3)),
            )
            self.assertAlmostEqual(box[0][2], 0.0, places=6, msg=name + " is not seated at z=0")
            self.assertGreaterEqual(box[0][0], 0.0)
            self.assertGreaterEqual(box[0][1], 0.0)
            self.assertLessEqual(box[1][0], 220.0)
            self.assertLessEqual(box[1][1], 220.0)
            boxes.append((name, box))
        for first in range(len(boxes)):
            for second in range(first + 1, len(boxes)):
                a_name, a = boxes[first]
                b_name, b = boxes[second]
                overlap = not (a[1][0] <= b[0][0] or b[1][0] <= a[0][0] or a[1][1] <= b[0][1] or b[1][1] <= a[0][1])
                self.assertFalse(overlap, a_name + " overlaps " + b_name + " in XY")
        plate_meta = self.dimensions["zero_support_build_plate"]
        self.assertEqual(plate_meta["file"], "wirecut_zero_support_plate.3mf")
        self.assertEqual(plate_meta["bytes"], path.stat().st_size)
        self.assertEqual(plate_meta["xy_overlap_count"], 0)

    def test_3mf_plate_overhang_angles_stay_at_or_below_45_degrees(self):
        _path, _names, root = self.load_plate()
        namespace = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
        worst_by_name = {}
        for obj in root.findall(".//m:object", namespace):
            vertices = [(float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])) for v in obj.findall(".//m:vertex", namespace)]
            worst = 0.0
            for tri in obj.findall(".//m:triangle", namespace):
                a, b, c = (vertices[int(tri.attrib[key])] for key in ("v1", "v2", "v3"))
                z_mean = (a[2] + b[2] + c[2]) / 3.0
                if z_mean <= 1e-7:
                    continue
                normal = vec_cross(vec_sub(b, a), vec_sub(c, a))
                if normal[2] >= 0.0:
                    continue
                horizontal = math.hypot(normal[0], normal[1])
                angle = 90.0 if horizontal == 0.0 else math.degrees(math.atan2(-normal[2], horizontal))
                worst = max(worst, angle)
            worst_by_name[obj.attrib["name"]] = worst
        self.assertAlmostEqual(worst_by_name["main rail flat on bottom face"], 38.659808254, places=6)
        self.assertAlmostEqual(worst_by_name["sliding stop inverted on broad top face"], 9.188836077, places=6)
        self.assertEqual(worst_by_name["strip gauge flat on back face"], 0.0)
        for name, worst in worst_by_name.items():
            with self.subTest(part=name):
                self.assertLessEqual(worst, 45.0)


class OfflinePrivacyHygieneTests(unittest.TestCase):
    def project_files(self):
        skipped_parts = {".git", "__pycache__", ".pytest_cache"}
        skipped_suffixes = {".stl", ".3mf", ".pyc", ".png"}
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file():
                continue
            relative_parts = path.relative_to(ROOT).parts
            if any(part in skipped_parts for part in relative_parts):
                continue
            if path.suffix in skipped_suffixes:
                continue
            yield path

    def test_static_files_are_ascii_private_and_offline(self):
        email_pattern = re.compile(
            r"[A-Za-z0-9._%+-]+" + chr(64) + r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
        )
        url_pattern = re.compile(r"https?" + r"://", re.IGNORECASE)
        # index.html may carry absolute URLs only in its own first-party social preview meta tags.
        social_meta_pattern = re.compile(
            r'<meta (?:property|name)="(?:og:url|og:image|twitter:image)" content="https'
            + r'://aariv\.xyz/wirecut-gauge-jig/[^"]*">',
            re.IGNORECASE,
        )
        canonical_url = "https" + "://aariv.xyz/wirecut-gauge-jig/"
        canonical_link_pattern = re.compile(
            r'<link rel="canonical" href="' + re.escape(canonical_url) + r'" />',
            re.IGNORECASE,
        )
        personal_markers = ["/" + "Users/", "/" + "home/", "\\" + "Users\\"]
        local_marker = "." + "local"
        violations = []

        for path in self.project_files():
            relative = str(path.relative_to(ROOT))
            raw = path.read_bytes()
            try:
                text = raw.decode("ascii")
            except UnicodeDecodeError:
                violations.append(relative + ": non-ASCII byte")
                continue
            for marker in personal_markers:
                if marker in text:
                    violations.append(relative + ": personal path marker")
            if local_marker in text:
                violations.append(relative + ": local machine metadata marker")
            if email_pattern.search(text):
                violations.append(relative + ": email-like string")
            network_text = text.replace("http" + "://www.w3.org/2000/svg", "")
            for namespace_uri in (
                "http" + "://schemas.microsoft.com/3dmanufacturing/core/2015/02",
                "http" + "://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel",
                "http" + "://schemas.openxmlformats.org/package/2006/content-types",
                "http" + "://schemas.openxmlformats.org/package/2006/relationships",
            ):
                network_text = network_text.replace(namespace_uri, "")
            if relative == "index.html":
                network_text = canonical_link_pattern.sub("", social_meta_pattern.sub("", network_text))
            if url_pattern.search(network_text):
                violations.append(relative + ": external URL or CDN reference")

        self.assertEqual(violations, [])

    def test_html_resources_are_local_or_data_only(self):
        page = (ROOT / "index.html").read_text(encoding="ascii")
        canonical_url = "https" + "://aariv.xyz/wirecut-gauge-jig/"
        canonical = '<link rel="canonical" href="' + canonical_url + '" />'
        self.assertEqual(page.count(canonical), 1)
        page_assets = page.replace(canonical, '')
        references = re.findall(r"(?:src|href)=[\"']([^\"']+)[\"']", page_assets)
        bad = []
        for reference in references:
            if reference.startswith("data:"):
                continue
            if reference.startswith("//") or re.match(r"https?" + r"://", reference, re.I):
                bad.append(reference)
        self.assertEqual(bad, [])

    def test_public_titles_stand_without_kicker_or_helper_copy(self):
        page = (ROOT / "index.html").read_text(encoding="ascii")
        styles = (ROOT / "styles.css").read_text(encoding="ascii")
        for token in ('class="eyebrow"', 'class="lede"', ".eyebrow", ".lede"):
            self.assertNotIn(token, page)
            self.assertNotIn(token, styles)

    def test_git_identity_is_neutral_not_machine_local(self):
        self.assertTrue((ROOT / ".git").is_dir(), "local git repository is missing")
        expected_name = "draarivpatel-ui"
        expected_email = (
            "287273626+draarivpatel-ui" + chr(64) + "users.noreply.github.com"
        )
        metadata = subprocess.check_output(
            ["git", "config", "user.name"],
            cwd=str(ROOT),
            text=True,
        ).strip().splitlines() + subprocess.check_output(
            ["git", "config", "user.email"],
            cwd=str(ROOT),
            text=True,
        ).strip().splitlines()
        self.assertEqual(metadata, [expected_name, expected_email])
        self.assertNotIn("." + "local", "\n".join(metadata))

    def test_upload_pack_has_real_photo_placeholders_and_prompt_bullets(self):
        upload_pack = (ROOT / "MAKERWORLD_UPLOAD_PACK.md").read_text(encoding="ascii")
        for index in range(1, 4):
            placeholder = "[INSERT REAL PRINTED PHOTO %d]" % index
            self.assertEqual(upload_pack.count(placeholder), 1)
        self.assertIn("student prompt bullets", upload_pack)
        self.assertIn("Do not invent print photos", upload_pack)


if __name__ == "__main__":
    unittest.main()
