import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import asyncio


from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
import sys

if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app.material_repository import (  # noqa: E402
    MaterialDocumentError,
    MaterialRevisionConflict,
    MaterialRepository,
    normalize_material_document,
)
from app.material_surface import resolve_surface  # noqa: E402
from app import main as main_module  # noqa: E402


class MaterialRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "portable root"
        self.root.mkdir()
        self.database = self.root / "data" / "materials.sqlite3"
        self.repo = MaterialRepository(self.database, base_dir=self.root)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_round_trip_keeps_zero_values_and_material_maps(self):
        source = self.root / "sample" / "wood.png"
        document = {
            "id": "wood-21386",
            "custom_name": "Gỗ sồi",
            "base_color": {"name": "wood.png", "path": str(source)},
            "bump": {"name": "wood-height.png", "path": str(self.root / "sample" / "height.png")},
            "normal": None,
            "noise": {"name": "wood-noise.png", "map_kind": "scalar"},
            "params": {"level": 0.0, "roughness": 0.0, "bump": 0.0, "ior": 1.52, "texture_scale": 2.2},
        }

        saved = self.repo.save(document, expected_revision=0)
        loaded = self.repo.get("wood-21386")

        self.assertEqual(saved["revision"], 1)
        self.assertEqual(loaded["params"]["level"], 0.0)
        self.assertEqual(loaded["params"]["roughness"], 0.0)
        self.assertEqual(loaded["params"]["bump"], 0.0)
        self.assertEqual(loaded["params"]["texture_scale"], 2.2)
        self.assertEqual(loaded["base_color"]["path"], str(source))
        self.assertEqual(loaded["noise"]["map_kind"], "scalar")
        self.assertEqual(loaded["schema_version"], 3)

    def test_save_uses_compare_and_swap_revision_to_prevent_lost_updates(self):
        first = {"id": "wood", "params": {"roughness": 0.2}}
        saved = self.repo.save(first, expected_revision=0)
        updated = dict(saved, params={"roughness": 0.7})

        latest = self.repo.save(updated, expected_revision=1)

        self.assertEqual(latest["revision"], 2)
        with self.assertRaises(MaterialRevisionConflict) as conflict:
            self.repo.save(dict(saved, params={"roughness": 0.4}), expected_revision=1)
        self.assertEqual(conflict.exception.current_revision, 2)
        self.assertEqual(self.repo.get("wood")["params"]["roughness"], 0.7)

    def test_portable_paths_are_stored_relative_and_resolved_against_current_root(self):
        relative_image = self.root / "sample" / "wood.png"
        document = {"id": "portable-wood", "base_color": {"path": str(relative_image)}}

        self.repo.save(document, expected_revision=0)
        with sqlite3.connect(self.database) as connection:
            stored_json = connection.execute(
                "SELECT document_json FROM material_documents WHERE id = ?", ("portable-wood",)
            ).fetchone()[0]

        self.assertIn("upgrade4k://sample/wood.png", stored_json)
        self.assertEqual(self.repo.get("portable-wood")["base_color"]["path"], str(relative_image))

    def test_v1_migration_is_repeatable_and_does_not_guess_ior(self):
        legacy = {"id": "legacy", "params": {"ior": 1.52, "bump": 0.0}}

        first = normalize_material_document(legacy, base_dir=self.root)
        second = normalize_material_document(first, base_dir=self.root)

        self.assertEqual(first["schema_version"], 3)
        self.assertEqual(first["params"]["ior"], 1.52)
        self.assertEqual(first["params"]["bump"], 0.0)
        self.assertEqual(second["params"]["ior"], 1.52)
        self.assertEqual(first.get("migration"), second.get("migration"))

    def test_legacy_documents_migrate_to_explicit_combined_surface_state(self):
        document = {
            "id": "legacy-21386",
            "bump": {"path": str(self.root / "height.jpg"), "map_kind": "height"},
            "normal": {"path": str(self.root / "normal.png"), "map_kind": "normal"},
            "params": {"bump": 0.2},
        }

        normalized = normalize_material_document(document, base_dir=self.root)

        self.assertEqual(normalized["surface"]["mode"], "combined")
        self.assertTrue(normalized["surface"]["maps"]["height"]["enabled"])
        self.assertTrue(normalized["surface"]["maps"]["normal"]["enabled"])

    def test_saved_height_only_surface_choice_does_not_enable_a_new_normal_map(self):
        document = {
            "id": "height-only",
            "bump": {"path": str(self.root / "height.jpg"), "map_kind": "height"},
            "normal": {"path": str(self.root / "new-normal.png"), "map_kind": "normal"},
            "surface": {
                "schema_version": 2,
                "mode": "height",
                "normal_strength": 0.35,
                "height_amount": 0.2,
                "height_distance_mm": 0.8,
                "maps": {"height": {"enabled": True}, "normal": {"enabled": False}},
            },
        }

        normalized = normalize_material_document(document, base_dir=self.root)

        self.assertEqual(normalized["surface"]["mode"], "height")
        self.assertTrue(normalized["surface"]["maps"]["height"]["enabled"])
        self.assertFalse(normalized["surface"]["maps"]["normal"]["enabled"])

    def test_shared_height_choice_survives_save_without_a_local_map_asset(self):
        document = {
            "id": "shared-wood",
            "params": {},
            "surface": {
                "schema_version": 2,
                "mode": "height",
                "normal_strength": 0.35,
                "height_amount": 0.2,
                "height_distance_mm": 0.8,
                "maps": {"height": {"enabled": True}},
            },
        }

        normalized = normalize_material_document(document, base_dir=self.root)
        resolved = resolve_surface(normalized, {"path": "shared-height.jpg", "map_kind": "height"})

        self.assertTrue(normalized["surface"]["maps"]["height"]["enabled"])
        self.assertTrue(resolved["maps"]["height"]["enabled"])

    def test_v2_document_migrates_without_inventing_missing_source_provenance(self):
        source = {"id": "oak", "schema_version": 2, "params": {"roughness": 0.4}}

        migrated = normalize_material_document(source, self.root)

        self.assertEqual(migrated["schema_version"], 3)
        self.assertNotIn("source", migrated)
        self.assertEqual(migrated["id"], "oak")

    def test_source_provenance_round_trips_without_absolute_texture_root(self):
        source = {
            "version": 1,
            "collection_id": "a" * 16,
            "material_key": "oak--key",
            "root_name": "Thư viện gỗ",
            "relative_dir": "Sồi/21386",
            "display_code": "21386",
            "origin_status": "known",
        }
        document = {"id": "oak--key", "source": source, "params": {"roughness": 0.4}}

        saved = self.repo.save(document, expected_revision=0)
        loaded = self.repo.get("oak--key")

        self.assertEqual(loaded["source"], source)
        self.assertNotIn(str(self.root), str(saved))

    def test_source_provenance_rejects_absolute_or_traversing_relative_paths(self):
        invalid_sources = [
            {"version": 1, "collection_id": "a" * 16, "material_key": "oak--key", "root_name": "Wood", "relative_dir": "C:/Wood", "display_code": "oak", "origin_status": "known"},
            {"version": 1, "collection_id": "a" * 16, "material_key": "oak--key", "root_name": "Wood", "relative_dir": "../Other", "display_code": "oak", "origin_status": "known"},
        ]
        for source in invalid_sources:
            with self.subTest(source=source):
                with self.assertRaises(MaterialDocumentError):
                    normalize_material_document({"id": "oak", "source": source}, self.root)
    def test_non_finite_numbers_are_rejected_instead_of_silently_defaulted(self):
        with self.assertRaises(MaterialDocumentError):
            normalize_material_document({"id": "broken", "params": {"roughness": float("nan")}}, base_dir=self.root)

    def test_document_size_and_identifier_are_bounded(self):
        with self.assertRaises(MaterialDocumentError):
            normalize_material_document({"id": "../outside", "params": {}}, base_dir=self.root)
        with self.assertRaises(MaterialDocumentError):
            normalize_material_document({"id": "large", "notes": "x" * (2 * 1024 * 1024 + 1)}, base_dir=self.root)

    def test_document_api_saves_lists_and_reports_revision_conflicts(self):
        previous_repository = main_module._material_document_repository
        main_module._material_document_repository = self.repo
        try:
            first = main_module.api_save_material_document(
                "api-wood",
                {"expected_revision": 0, "document": {"id": "api-wood", "params": {"roughness": 0.3}}},
            )
            listed = main_module.api_list_material_documents()
            self.assertEqual(first["document"]["revision"], 1)
            self.assertEqual(listed["documents"][0]["id"], "api-wood")

            with self.assertRaises(main_module.HTTPException) as conflict:
                main_module.api_save_material_document(
                    "api-wood",
                    {"expected_revision": 0, "document": {"id": "api-wood", "params": {"roughness": 0.8}}},
                )
            self.assertEqual(conflict.exception.status_code, 409)
            self.assertEqual(self.repo.get("api-wood")["params"]["roughness"], 0.3)
        finally:
            main_module._material_document_repository = previous_repository

    def test_scan_route_returns_saved_documents_for_matching_material_ids(self):
        self.repo.save(
            {"id": "scan-wood", "base_color": {"path": str(self.root / "custom.png")}, "params": {"roughness": 0.0}},
            expected_revision=0,
        )
        previous_repository = main_module._material_document_repository
        main_module._material_document_repository = self.repo
        scan_result = {
            "success": True,
            "materials": [{"id": "scan-wood", "base_color": {"path": "scanned.png"}, "params": {"roughness": 0.3}}],
        }
        try:
            with patch.object(main_module, "scan_folder_with_material_grouping", return_value=scan_result):
                result = asyncio.run(main_module.api_material_scan_folder("sample"))
            self.assertEqual(result["saved_documents"][0]["revision"], 1)
            self.assertEqual(result["saved_documents"][0]["params"]["roughness"], 0.0)
            self.assertEqual(result["materials"][0]["base_color"]["path"], "scanned.png")
        finally:
            main_module._material_document_repository = previous_repository

    def test_scan_migrates_one_unambiguous_legacy_document_to_source_identity(self):
        legacy = self.repo.save(
            {"id": "21386", "custom_name": "Tên riêng", "params": {"roughness": 0.0}},
            expected_revision=0,
        )
        previous_repository = main_module._material_document_repository
        main_module._material_document_repository = self.repo
        source = {
            "version": 1,
            "collection_id": "a" * 16,
            "material_key": "21386--folder-key",
            "root_name": "Wood",
            "relative_dir": "Sồi/21386",
            "display_code": "21386",
            "origin_status": "known",
        }
        scan_result = {
            "success": True,
            "materials": [{
                "id": source["material_key"],
                "display_code": "21386",
                "source": source,
                "custom_name": "21386-render-3dsmax",
                "params": {"roughness": 0.3},
            }],
        }
        try:
            with patch.object(main_module, "scan_folder_with_material_grouping", return_value=scan_result):
                result = asyncio.run(main_module.api_material_scan_folder("sample"))
            migrated = result["saved_documents"][0]
            self.assertEqual(migrated["id"], source["material_key"])
            self.assertEqual(migrated["custom_name"], "Tên riêng")
            self.assertEqual(migrated["params"]["roughness"], 0.0)
            self.assertEqual(migrated["source"]["legacy_revision"], legacy["revision"])
            self.assertEqual(self.repo.get("21386")["custom_name"], "Tên riêng")
        finally:
            main_module._material_document_repository = previous_repository


if __name__ == "__main__":
    unittest.main()
