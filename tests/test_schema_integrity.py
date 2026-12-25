"""Unit tests for schema integrity, manifest, translations, and services validation."""

import ast
import csv
import glob
import json
import os
import re
import struct
import sys
import unittest
from typing import Any

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
import setup_mocks  # noqa: F401

from custom_components.arotherm_genia_ebusd.const import (
    DOMAIN,
    SERVICE_CANCEL_HOLIDAY_MODE,
    SERVICE_CANCEL_QUICK_VETO,
    SERVICE_CANCEL_VENTILATION_BOOST,
    SERVICE_DUMP_MQTT_VALUES,
    SERVICE_FORCE_DHW_BOOST,
    SERVICE_QUICK_VETO,
    SERVICE_READ_PARAMETER,
    SERVICE_READ_TIME_PROGRAM,
    SERVICE_RECORD_TOPIC_CHANGES,
    SERVICE_SEND_HEX_COMMAND,
    SERVICE_SET_HOLIDAY_MODE,
    SERVICE_SET_LEGIONELLA_PROTECTION,
    SERVICE_SET_WEEKLY_TIMER,
    SERVICE_START_VENTILATION_BOOST,
    SERVICE_WRITE_PARAMETER,
    SERVICE_WRITE_TIME_PROGRAM,
)


class TestSchemaIntegrity(unittest.TestCase):
    """Test manifest.json, hacs.json, translation files, and services.yaml."""

    def setUp(self) -> None:
        """Set up file paths."""
        self.root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self.component_dir = os.path.join(
            self.root_dir, "custom_components", "arotherm_genia_ebusd"
        )
        self.manifest_path = os.path.join(self.component_dir, "manifest.json")
        self.hacs_path = os.path.join(self.root_dir, "hacs.json")
        self.strings_path = os.path.join(self.component_dir, "strings.json")
        self.icons_path = os.path.join(self.component_dir, "icons.json")
        self.translations_dir = os.path.join(self.component_dir, "translations")
        self.services_path = os.path.join(self.component_dir, "services.yaml")

    def test_manifest_schema(self) -> None:
        """Verify manifest.json adheres to official Home Assistant requirements."""
        self.assertTrue(os.path.exists(self.manifest_path), "manifest.json missing")
        with open(self.manifest_path, "r", encoding="utf-8") as fp:
            manifest = json.load(fp)

        # Mandatory Hassfest fields
        required_keys = [
            "domain",
            "name",
            "categories",
            "codeowners",
            "config_flow",
            "documentation",
            "iot_class",
            "issue_tracker",
            "version",
        ]
        for key in required_keys:
            self.assertIn(key, manifest, f"Missing key in manifest.json: {key}")

        # Hassfest key ordering: domain, name, then alphabetical
        keys = list(manifest.keys())
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]))

        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["domain"], "arotherm_genia_ebusd")
        self.assertTrue(manifest["config_flow"])
        self.assertIn(
            manifest["iot_class"],
            ["local_push", "local_polling", "cloud_push", "cloud_polling"],
        )
        self.assertTrue(isinstance(manifest["categories"], list))
        self.assertTrue(1 <= len(manifest["categories"]) <= 3)
        self.assertTrue(isinstance(manifest["codeowners"], list))
        self.assertGreater(len(manifest["codeowners"]), 0)

    def test_hacs_schema(self) -> None:
        """Verify hacs.json conforms to HACS Action validation requirements."""
        self.assertTrue(os.path.exists(self.hacs_path), "hacs.json missing")
        with open(self.hacs_path, "r", encoding="utf-8") as fp:
            hacs = json.load(fp)

        self.assertIn("name", hacs)
        self.assertIn("render_readme", hacs)
        self.assertIn("homeassistant", hacs)
        self.assertTrue(hacs["render_readme"])

        # Validate Home Assistant version format (e.g. 2024.4.0)
        version_pattern = r"^\d{4}\.\d{1,2}\.\d{1,2}$"
        self.assertTrue(
            re.match(version_pattern, hacs["homeassistant"]),
            f"Invalid HA version in hacs.json: {hacs['homeassistant']}",
        )

    def test_translations_parity(self) -> None:
        """Verify complete parity between strings.json and all translations/*.json locales."""
        with open(self.strings_path, "r", encoding="utf-8") as fp:
            strings = json.load(fp)

        expected_locales = (
            "en.json",
            "es.json",
            "de.json",
            "fr.json",
            "it.json",
            "pt.json",
        )
        locale_files = sorted(
            f for f in os.listdir(self.translations_dir) if f.endswith(".json")
        )
        for expected in expected_locales:
            self.assertIn(
                expected, locale_files, f"Missing translation file: {expected}"
            )

        locales: dict[str, dict] = {}
        for fname in locale_files:
            fpath = os.path.join(self.translations_dir, fname)
            with open(fpath, "r", encoding="utf-8") as fp:
                locales[fname] = json.load(fp)

        # Check top-level sections, config steps, entity platforms, and services parity
        strings_steps = set(strings.get("config", {}).get("step", {}).keys())
        strings_entities = set(strings.get("entity", {}).keys())
        strings_services = set(strings.get("services", {}).keys())
        self.assertIn("user", strings_steps)
        self.assertIn("models", strings_steps)
        self.assertIn("set_weekly_timer", strings_services)
        self.assertIn("force_dhw_boost", strings_services)

        for fname, data in locales.items():
            self.assertEqual(set(strings.keys()), set(data.keys()), fname)
            self.assertEqual(
                strings_steps,
                set(data.get("config", {}).get("step", {}).keys()),
                fname,
            )
            self.assertEqual(
                strings_entities, set(data.get("entity", {}).keys()), fname
            )
            self.assertEqual(
                strings_services, set(data.get("services", {}).keys()), fname
            )

        # Every service declared in services.yaml must also have translations
        with open(self.services_path, "r", encoding="utf-8") as fp:
            yaml_services = {
                line.rstrip(":")
                for line in fp.read().splitlines()
                if line and not line[0].isspace() and line.endswith(":")
            }
        self.assertEqual(yaml_services, strings_services)

        # Check for empty strings or HTML-like tags in all translation files (Hassfest requirement)
        def check_translation_strings(obj: dict | list | str, path: str = "") -> None:
            if isinstance(obj, dict):
                for k, v in obj.items():
                    check_translation_strings(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    check_translation_strings(v, f"{path}[{i}]")
            elif isinstance(obj, str):
                self.assertGreater(
                    len(obj.strip()),
                    0,
                    f"Empty translation string found at: {path}",
                )
                self.assertIsNone(
                    re.search(r"<[^>]+>", obj),
                    f"HTML-like tag disallowed by Hassfest at {path}: {obj}",
                )
                self.assertIsNone(
                    re.search(r"https?://", obj),
                    f"Raw URL disallowed by Hassfest in translations (use placeholders) at {path}: {obj}",
                )

        check_translation_strings(strings, "strings.json")
        for fname, data in locales.items():
            check_translation_strings(data, fname)

        # Recursive key parity and {placeholder} parity across strings.json and every locale
        placeholder_re = re.compile(r"\{([a-zA-Z0-9_]+)\}")

        def check_recursive_parity(
            ref: dict | list | str,
            other: dict | list | str,
            other_name: str,
            path: str = "",
        ) -> None:
            self.assertEqual(
                type(ref),
                type(other),
                f"Type mismatch at '{path}' between strings.json and {other_name}",
            )
            if isinstance(ref, dict) and isinstance(other, dict):
                self.assertEqual(
                    set(ref.keys()),
                    set(other.keys()),
                    f"Key mismatch at '{path}' between strings.json and {other_name}",
                )
                for key in ref:
                    check_recursive_parity(
                        ref[key],
                        other[key],
                        other_name,
                        f"{path}.{key}" if path else key,
                    )
            elif isinstance(ref, str) and isinstance(other, str):
                ref_ph = set(placeholder_re.findall(ref))
                other_ph = set(placeholder_re.findall(other))
                self.assertEqual(
                    ref_ph,
                    other_ph,
                    f"Placeholder mismatch at '{path}' between strings.json ({ref_ph}) and {other_name} ({other_ph})",
                )

        for fname, data in locales.items():
            check_recursive_parity(strings, data, fname)

    def test_services_yaml(self) -> None:
        """Verify services.yaml exposes services registered in __init__.py."""
        self.assertTrue(os.path.exists(self.services_path), "services.yaml missing")
        with open(self.services_path, "r", encoding="utf-8") as fp:
            content = fp.read()

        # Check that registered service constants are documented in services.yaml
        self.assertIn(f"{SERVICE_SET_WEEKLY_TIMER}:", content)
        self.assertIn(f"{SERVICE_FORCE_DHW_BOOST}:", content)
        self.assertIn(f"{SERVICE_SET_LEGIONELLA_PROTECTION}:", content)
        self.assertIn(f"{SERVICE_SET_HOLIDAY_MODE}:", content)
        self.assertIn(f"{SERVICE_CANCEL_HOLIDAY_MODE}:", content)
        self.assertIn(f"{SERVICE_QUICK_VETO}:", content)
        self.assertIn(f"{SERVICE_CANCEL_QUICK_VETO}:", content)
        self.assertIn(f"{SERVICE_START_VENTILATION_BOOST}:", content)
        self.assertIn(f"{SERVICE_CANCEL_VENTILATION_BOOST}:", content)
        self.assertIn(f"{SERVICE_DUMP_MQTT_VALUES}:", content)
        self.assertIn(f"{SERVICE_RECORD_TOPIC_CHANGES}:", content)
        self.assertIn(f"{SERVICE_SEND_HEX_COMMAND}:", content)
        self.assertIn(f"{SERVICE_READ_PARAMETER}:", content)
        self.assertIn(f"{SERVICE_WRITE_PARAMETER}:", content)
        self.assertIn(f"{SERVICE_READ_TIME_PROGRAM}:", content)
        self.assertIn(f"{SERVICE_WRITE_TIME_PROGRAM}:", content)

        # Check basic schema presence: name, description, fields
        self.assertIn("name:", content)
        self.assertIn("description:", content)
        self.assertIn("fields:", content)

        # send_hex_command optional host/port must not specify hardcoded defaults
        # that override configured TCP integration options in Developer Tools UI.
        send_hex_section = content.split(f"{SERVICE_SEND_HEX_COMMAND}:", 1)[1]
        self.assertNotIn('default: "127.0.0.1"', send_hex_section)
        self.assertNotIn("default: 8888", send_hex_section)

    def test_brand_assets(self) -> None:
        """Verify Home Assistant local brand icons exist as valid RGBA PNGs with exact dimensions."""
        brand_dir = os.path.join(self.component_dir, "brand")
        expected = {
            "icon.png": (256, 256),
            "icon@2x.png": (512, 512),
            "logo.png": (256, 256),
            "logo@2x.png": (512, 512),
        }
        for filename, (exp_w, exp_h) in expected.items():
            path = os.path.join(brand_dir, filename)
            self.assertTrue(os.path.exists(path), f"Missing brand asset: {filename}")
            with open(path, "rb") as fp:
                header = fp.read(26)
            # PNG signature (8 bytes) + IHDR length (4) + 'IHDR' (4) + width (4) + height (4) + bit_depth (1) + color_type (1)
            self.assertEqual(
                header[:8], b"\x89PNG\r\n\x1a\n", f"{filename} is not a valid PNG"
            )
            self.assertEqual(header[12:16], b"IHDR")
            width, height, bit_depth, color_type = struct.unpack(">IIBB", header[16:26])
            self.assertEqual(
                (width, height), (exp_w, exp_h), f"Invalid dimensions for {filename}"
            )
            self.assertEqual(bit_depth, 8)
            self.assertEqual(
                color_type,
                6,
                f"{filename} must be RGBA (color_type=6) for transparency",
            )

    def test_icons_schema(self) -> None:
        """Verify icons.json exists, complies with HACS/Hassfest and maps to valid MDI icons."""
        self.assertTrue(
            os.path.exists(self.icons_path), "icons.json missing in integration root"
        )
        with open(self.icons_path, "r", encoding="utf-8") as fp:
            icons = json.load(fp)

        # MDI validation pattern: must start with 'mdi:' followed by lowercase alphanumeric/hyphen
        mdi_pattern = re.compile(r"^mdi:[a-z0-9-]+$")

        def validate_icons(obj: Any, path: str = "") -> None:
            if isinstance(obj, str):
                self.assertTrue(
                    obj.startswith("mdi:"),
                    f"Icon at {path} ('{obj}') must start with 'mdi:'",
                )
                self.assertTrue(
                    mdi_pattern.match(obj),
                    f"Icon at {path} ('{obj}') contains invalid characters",
                )
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    validate_icons(v, f"{path}.{k}" if path else k)
            elif isinstance(obj, list):
                for idx, v in enumerate(obj):
                    validate_icons(v, f"{path}[{idx}]")

        validate_icons(icons)

        # Verify services mapped in icons.json exist in services.yaml
        with open(self.services_path, "r", encoding="utf-8") as fp:
            services_content = fp.read()

        for service_name in icons.get("services", {}):
            self.assertIn(
                f"{service_name}:",
                services_content,
                f"Service '{service_name}' in icons.json does not exist in services.yaml",
            )

        # Verify entities mapped in icons.json exist in strings.json
        with open(self.strings_path, "r", encoding="utf-8") as fp:
            strings_data = json.load(fp)

        strings_entities = strings_data.get("entity", {})
        for platform, entities in icons.get("entity", {}).items():
            self.assertIn(
                platform,
                strings_entities,
                f"Platform '{platform}' in icons.json not found in strings.json",
            )
            for entity_key in entities:
                self.assertIn(
                    entity_key,
                    strings_entities[platform],
                    f"Entity '{platform}.{entity_key}' in icons.json not found in strings.json",
                )

        # Confirm critical dynamic state icon mappings
        self.assertIn("dhw_water_heater", icons["entity"]["water_heater"])
        self.assertIn("hmu_status_code", icons["entity"]["sensor"])
        self.assertIn("zone_1_climate", icons["entity"]["climate"])
        self.assertIn("z1_op_mode", icons["entity"]["select"])
        self.assertIn("dhw_boost_switch", icons["entity"]["switch"])

        # Verify 100% explicit MDI icon coverage for all hmu_status_code states
        expected_hmu_states = set(
            strings_entities["sensor"]["hmu_status_code"]["state"].keys()
        )
        icon_hmu_states = set(
            icons["entity"]["sensor"]["hmu_status_code"]["state"].keys()
        )
        self.assertEqual(
            expected_hmu_states - icon_hmu_states,
            set(),
            "Missing hmu_status_code state icons in icons.json",
        )
        for state_key, icon_val in icons["entity"]["sensor"]["hmu_status_code"][
            "state"
        ].items():
            self.assertTrue(
                isinstance(icon_val, str) and icon_val.startswith("mdi:"),
                f"Invalid icon '{icon_val}' for hmu_status_code.{state_key}",
            )

    def test_ebusd_csv_field_types(self) -> None:
        """Verify that all eBUSd CSV definitions contain strictly valid eBUSd data types."""
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration")
        csv_files = glob.glob(
            os.path.join(ebusd_cfg_dir, "**", "*.csv"), recursive=True
        )
        self.assertGreater(len(csv_files), 0, "No CSV configuration files found")

        # Official ebusd field type prefixes (Wiki 4.1 Data-types)
        valid_prefixes = (
            "HEX",
            "IGN",
            "UCH",
            "SCH",
            "UIN",
            "SIN",
            "ULG",
            "SLG",
            "FLT",
            "EXP",
            "D1C",
            "D1B",
            "D2C",
            "D2B",
            "HTM",
            "BDA",
            "BTI",
            "BTM",
            "VTI",
            "VTM",
            "DAY",
            "BI",
            "STR",
            "TTH",
            "TTM",
            "PIN",
            "HDA",
            "HTI",
        )

        for csv_path in csv_files:
            rel_path = os.path.relpath(csv_path, self.root_dir)
            with open(csv_path, "r", encoding="utf-8", errors="replace") as fp:
                for line_no, raw_line in enumerate(fp, start=1):
                    line = raw_line.strip()
                    if not line or line.startswith(("#", "*")):
                        continue
                    parts = next(iter(csv.reader([line])))
                    # In ebusd CSV files, fields are formatted in groups of 6:
                    # name (idx 9), part (idx 10), type (idx 11), divisor (idx 12), unit (idx 13), comment (idx 14)
                    for idx in range(9, len(parts), 6):
                        if idx + 2 < len(parts):
                            fname = parts[idx].strip()
                            ftype = parts[idx + 2].strip()
                            if ftype and fname != "*name":
                                base_type = ftype.split(":")[0].upper()
                                self.assertTrue(
                                    any(
                                        base_type.startswith(vp)
                                        for vp in valid_prefixes
                                    ),
                                    f"Invalid ebusd field type '{ftype}' for field '{fname}' in {rel_path}:{line_no}",
                                )

    def test_ebusd_csv_first_line_header(self) -> None:
        """Verify that all eBUSd CSV files start immediately with the header definition on line 1.

        ebusd daemon requires line 1 to be the column header; comments before line 1
        prevent the parser from properly detecting the column format and loading messages.
        """
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration")
        csv_files = glob.glob(
            os.path.join(ebusd_cfg_dir, "**", "*.csv"), recursive=True
        )
        self.assertGreater(len(csv_files), 0, "No CSV configuration files found")
        expected_header = "type,circuit,level,name,comment,qq,zz,pbsb,id,*name,part,type,divisor/values,unit,comment"

        for csv_path in csv_files:
            rel_path = os.path.relpath(csv_path, self.root_dir)
            with open(csv_path, "r", encoding="utf-8") as fp:
                first_line = fp.readline().strip()
            self.assertEqual(
                first_line,
                expected_header,
                f"CSV file '{rel_path}' must begin with the header definition on line 1, found: {first_line!r}",
            )

    def test_ebusd_csv_no_duplicate_ids(self) -> None:
        """Verify that no eBUSd CSV definition contains duplicate (type, pbsb, id) entries.

        Duplicate IDs cause the ebusd parser to abort reading the CSV file with
        'ERR: duplicate entry, duplicate ID', leaving subsequent registers unloaded.
        """
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration")
        csv_files = glob.glob(
            os.path.join(ebusd_cfg_dir, "**", "*.csv"), recursive=True
        )
        self.assertGreater(len(csv_files), 0, "No CSV configuration files found")

        for csv_path in csv_files:
            rel_path = os.path.relpath(csv_path, self.root_dir)
            seen_entries: dict[tuple[str, str, str, str, str], int] = {}
            with open(csv_path, "r", encoding="utf-8", errors="replace") as fp:
                for line_no, raw_line in enumerate(fp, start=1):
                    line = raw_line.strip()
                    if not line or line.startswith(("#", "*")):
                        continue
                    parts = next(csv.reader([line]))
                    if len(parts) >= 9:
                        cmd_type = parts[0].strip()
                        circuit = parts[1].strip()
                        level = parts[2].strip()
                        pbsb = parts[7].strip()
                        msg_id = parts[8].strip()
                        key = (cmd_type, circuit, level, pbsb, msg_id)
                        self.assertNotIn(
                            key,
                            seen_entries,
                            f"Duplicate ID in {rel_path}:{line_no} matching line {seen_entries.get(key)}: {key}",
                        )
                        seen_entries[key] = line_no

    def test_hmu_csvs_stay_identical(self) -> None:
        """Verify that 08.hmu.csv and 08.hmu.HW5103.csv stay byte-for-byte identical.

        ebusd prioritizes 08.hmu.HW5103.csv when matching HW=5103. Both files
        must stay byte-for-byte identical so that updating either file ensures parity.
        """
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration", "vaillant")
        hmu_path = os.path.join(ebusd_cfg_dir, "08.hmu.csv")
        hmu_hw_path = os.path.join(ebusd_cfg_dir, "08.hmu.HW5103.csv")
        self.assertTrue(os.path.exists(hmu_path), "08.hmu.csv missing")
        self.assertTrue(os.path.exists(hmu_hw_path), "08.hmu.HW5103.csv missing")
        with open(hmu_path, "rb") as fp:
            hmu_bytes = fp.read()
        with open(hmu_hw_path, "rb") as fp:
            hmu_hw_bytes = fp.read()
        self.assertEqual(
            hmu_bytes,
            hmu_hw_bytes,
            "08.hmu.HW5103.csv must be byte-for-byte identical to 08.hmu.csv",
        )

        # Verify HW=5103 refrigerant circuit addresses (EXP via b509, not HMUX0 SIN/16)
        hmu_msgs: dict[str, tuple[str, str]] = {}
        with open(hmu_hw_path, encoding="utf-8") as fp:
            for row in csv.reader(fp):
                if not row or row[0].startswith("#") or row[0].startswith("*"):
                    continue
                if len(row) >= 9 and row[3] and row[3] != "name":
                    hmu_msgs[row[3]] = (row[7].lower(), row[8].lower())
        self.assertEqual(hmu_msgs["RunDataCondensationTemp"], ("b509", "540200a60e"))
        self.assertEqual(hmu_msgs["RunDataEvaporationTemp"], ("b509", "540200a70e"))
        self.assertEqual(hmu_msgs["RunDataSuperheat"], ("b509", "540200a90e"))
        self.assertEqual(hmu_msgs["SubcoolingTemp"], ("b509", "540200aa0e"))
        self.assertEqual(hmu_msgs["RunDataCondensateTemp"], ("b509", "540200b608"))

        # Verify CompressorSilentOperationLevel uses 2-byte UIN (r & w) and CurrentYield/ConsumedPower use 32-bit SLG,10
        for csv_name in ("08.hmux0.csv", "08.hmu.csv", "08.hmu.HW5103.csv"):
            csv_path = os.path.join(ebusd_cfg_dir, csv_name)
            silent_rows = []
            with open(csv_path, encoding="utf-8") as fp:
                for row in csv.reader(fp):
                    if not row or row[0].startswith("#") or row[0].startswith("*"):
                        continue
                    if len(row) >= 13 and row[3] == "CompressorSilentOperationLevel":
                        silent_rows.append(row)
                        # Read row has ign,,IGN:3,,,,value,,UIN; write row has value,,UIN
                        if row[0].startswith("w"):
                            self.assertEqual(
                                row[11], "UIN", f"{csv_name} write must use UIN"
                            )
                        else:
                            self.assertEqual(
                                row[17], "UIN", f"{csv_name} read must use UIN"
                            )
                    if (
                        csv_name != "08.hmux0.csv"
                        and len(row) >= 19
                        and row[3] in ("CurrentYieldPower", "CurrentConsumedPower")
                    ):
                        self.assertEqual(
                            (row[17], row[18]),
                            ("SLG", "10"),
                            f"{csv_name} {row[3]} must use 32-bit SLG,10 to avoid >12.7 kW overflow",
                        )
            self.assertEqual(len(silent_rows), 2, f"{csv_name} silent rows count")

        # Guard against Issue #13: UPSTREAM_DEFAULT_CSV_MESSAGES must never overlap with shipped CSVs
        from custom_components.arotherm_genia_ebusd.const import (
            UPSTREAM_DEFAULT_CSV_MESSAGES,
        )

        for csv_name in ("08.hmu.csv", "08.hmu.HW5103.csv", "08.hmux0.csv"):
            csv_path = os.path.join(ebusd_cfg_dir, csv_name)
            shipped_names: set[str] = set()
            with open(csv_path, encoding="utf-8") as fp:
                for row in csv.reader(fp):
                    if not row or row[0].startswith("#") or row[0].startswith("*"):
                        continue
                    if len(row) >= 4 and row[3] and row[3] != "name":
                        shipped_names.add(row[3].lower())
            overlap = shipped_names & UPSTREAM_DEFAULT_CSV_MESSAGES
            self.assertFalse(
                overlap,
                f"UPSTREAM_DEFAULT_CSV_MESSAGES overlaps with {csv_name}: {overlap}",
            )

    def test_vwzio_csvs_message_parity(self) -> None:
        """Verify 76.vwzio.csv (HW=5103) and 76.vwzio.HW0504.csv (HW=0504) expose required messages with HW-specific addresses."""
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration", "vaillant")
        vwz_path = os.path.join(ebusd_cfg_dir, "76.vwzio.csv")
        vwz_hw_path = os.path.join(ebusd_cfg_dir, "76.vwzio.HW0504.csv")
        vwz_generic_path = os.path.join(ebusd_cfg_dir, "76.vwz.csv")
        self.assertTrue(os.path.exists(vwz_path), "76.vwzio.csv missing")
        self.assertTrue(os.path.exists(vwz_hw_path), "76.vwzio.HW0504.csv missing")
        self.assertTrue(os.path.exists(vwz_generic_path), "76.vwz.csv missing")
        with open(vwz_generic_path, "rb") as fp_gen:
            vwz_gen_bytes = fp_gen.read()
        self.assertNotIn(
            b"\r\n",
            vwz_gen_bytes,
            "76.vwz.csv must use Unix LF line endings",
        )
        vwz_gen_text = vwz_gen_bytes.decode("utf-8")
        self.assertIn(
            ",secondary_pump_status,,UCH,",
            vwz_gen_text,
            "76.vwz.csv must decode b512,0f byte 2 as secondary_pump_status (not sg_ready_status)",
        )
        self.assertNotIn(
            "sg_ready_status",
            vwz_gen_text,
            "76.vwz.csv must not map VWZ00 pump mode echo byte as sg_ready_status",
        )

        def _parse_msgs(path: str) -> dict[str, tuple[str, str]]:
            msgs: dict[str, tuple[str, str]] = {}
            with open(path, encoding="utf-8") as fp:
                for row in csv.reader(fp):
                    if not row or row[0].startswith("#") or row[0].startswith("*"):
                        continue
                    if len(row) >= 9 and row[3] and row[3] != "name":
                        msgs[row[3]] = (row[7].lower(), row[8].lower())
            return msgs

        vwz_5103 = _parse_msgs(vwz_path)
        vwz_0504 = _parse_msgs(vwz_hw_path)
        vwz_generic = _parse_msgs(vwz_generic_path)
        self.assertEqual(
            vwz_generic,
            vwz_5103,
            "76.vwz.csv must keep exact message/address parity with 76.vwzio.csv",
        )

        required_msgs = {
            "SetMode",
            "Status01",
            "RunStatsHeaterHc",
            "RunStatsHeaterHwc",
            "SecondaryCircuitStatus",
            "StationState",
            "PowerStatus",
            "PrEnergyElectricHc",
            "PrEnergyElectricHwc",
            "PrEnergyThermalHc",
            "PrEnergyThermalHwc",
            "RunStatsAuxHeaterSwitches",
            "RunStatsHwcValveSwitches",
            "RunStatsHeaterEnergy",
            "RunDataHeaterFlowTemp",
            "RunDataBackupHeaterPower",
            "RunDataBackupHeaterMaxPower",
            "RunStatsBackupHeaterHours",
            "ImmersionHeaterPower",
            "Currenterror",
            "Errorhistory",
            "ErrorMemorySlot",
        }
        for name in required_msgs:
            self.assertIn(name, vwz_5103, f"76.vwzio.csv missing {name}")
            self.assertIn(name, vwz_0504, f"76.vwzio.HW0504.csv missing {name}")

        # HW=5103 uses b51a counters + b509 a00a; HW=0504 uses b509 registers
        self.assertEqual(vwz_5103["RunStatsAuxHeaterSwitches"], ("b51a", "05ff324a"))
        self.assertEqual(vwz_5103["RunStatsHwcValveSwitches"], ("b51a", "05ff324b"))
        self.assertEqual(vwz_5103["RunStatsHeaterEnergy"], ("b51a", "05ff3249"))
        self.assertEqual(vwz_5103["RunStatsBackupHeaterHours"], ("b51a", "05ff3246"))
        self.assertEqual(vwz_5103["RunDataBackupHeaterPower"], ("b509", "540200a00a"))

        self.assertEqual(vwz_0504["RunStatsAuxHeaterSwitches"], ("b509", "540200c00b"))
        self.assertEqual(vwz_0504["RunStatsHwcValveSwitches"], ("b509", "540200c10b"))
        self.assertEqual(vwz_0504["RunStatsHeaterEnergy"], ("b509", "5402000c0b"))
        self.assertEqual(vwz_0504["RunStatsBackupHeaterHours"], ("b509", "540200bd0b"))
        self.assertEqual(vwz_0504["RunDataBackupHeaterPower"], ("b509", "540200bf0d"))

    def test_controller_csvs_stay_identical_and_valid_types(self) -> None:
        """Verify 15.*.csv parity, Unix LF line endings, and valid eBUSd message types."""
        ebusd_cfg_dir = os.path.join(self.root_dir, "ebusd-configuration")
        vaillant_dir = os.path.join(ebusd_cfg_dir, "vaillant")

        # 1. Verify all 9 controller CSVs stay byte-for-byte identical
        with open(os.path.join(vaillant_dir, "15.bass3.csv"), "rb") as fp:
            bass3_bytes = fp.read()
        for fname in (
            "15.720.csv",
            "15.bass2.csv",
            "15.basv3.csv",
            "15.basv2.csv",
            "15.ctlv2.csv",
            "15.ctlv3.csv",
            "15.ctls2.csv",
            "15.ctls3.csv",
        ):
            with open(os.path.join(vaillant_dir, fname), "rb") as fp:
                other_bytes = fp.read()
            self.assertEqual(
                bass3_bytes,
                other_bytes,
                f"{fname} must be byte-for-byte identical to 15.bass3.csv",
            )

        # 1b. Verify CirculationTimer and SilentTimer write rows send 0xFFFF sentinel
        # (IGN:2 pads with 0x0000 which BASS3/BASV3/CTLV3 rejects on b5 55 a6 writes)
        for line in bass3_bytes.decode("utf-8").splitlines():
            if line.startswith(("w,,,CirculationTimer_", "w,,,SilentTimer_")):
                self.assertIn(
                    ",ign_end,,HEX:2,=ffff,,",
                    line,
                    f"Timer write must pad with constant 0xFFFF: {line}",
                )

        # 2. Verify Unix LF line endings and valid message type tokens across all CSVs
        valid_type_tokens = {f"r{i}" for i in range(1, 10)} | {"r", "w", "u", "uw"}
        csv_files = glob.glob(
            os.path.join(ebusd_cfg_dir, "**", "*.csv"), recursive=True
        )
        for csv_path in csv_files:
            rel_path = os.path.relpath(csv_path, self.root_dir)
            with open(csv_path, "rb") as bfp:
                raw_bytes = bfp.read()
            self.assertNotIn(
                b"\r\n",
                raw_bytes,
                f"CSV file '{rel_path}' contains CRLF line endings; use LF for Linux ebusd compatibility",
            )
            for line_no, raw_line in enumerate(
                raw_bytes.decode("utf-8").splitlines(), start=1
            ):
                line = raw_line.strip()
                if not line or line.startswith(("#", "*", "type,")):
                    continue
                parts = next(csv.reader([line]))
                raw_type = re.sub(r"^\[[^\]]+\]", "", parts[0].strip())
                tokens = [t.strip() for t in raw_type.split(";") if t.strip()]
                self.assertGreater(
                    len(tokens), 0, f"Empty type in {rel_path}:{line_no}"
                )
                for tok in tokens:
                    self.assertIn(
                        tok,
                        valid_type_tokens,
                        f"Unexpected ebusd message type token '{tok}' in {rel_path}:{line_no}",
                    )

    def test_legacy_device_name_migration(self) -> None:
        """Verify _async_migrate_legacy_device_names updates legacy Spanish device registry names to English."""
        from unittest.mock import MagicMock, patch

        from homeassistant.helpers import device_registry as dr

        from custom_components.arotherm_genia_ebusd import (
            _async_migrate_legacy_device_names,
        )

        hass = MagicMock()
        entry = MagicMock()
        entry.entry_id = "test_entry_456"

        mock_dev_reg = MagicMock()

        # Legacy Spanish devices
        dev_outdoor = MagicMock()
        dev_outdoor.id = "dev_1"
        dev_outdoor.name = "GeniaAir Max ES 15 (Unidad Exterior)"
        dev_outdoor.name_by_user = None

        dev_controller = MagicMock()
        dev_controller.id = "dev_2"
        dev_controller.name = "MiPro Sense (Regulador Climático)"
        dev_controller.name_by_user = None

        dev_hydraulic = MagicMock()
        dev_hydraulic.id = "dev_3"
        dev_hydraulic.name = "HPIM 7 230V (Interfaz Hidráulica)"
        dev_hydraulic.name_by_user = None

        dev_thermostat = MagicMock()
        dev_thermostat.id = "dev_4"
        dev_thermostat.name = "MiPro Sense (Termostato Inalámbrico)"
        dev_thermostat.name_by_user = None

        # User-customized device (should NOT be overwritten)
        dev_custom = MagicMock()
        dev_custom.id = "dev_5"
        dev_custom.name = "Custom Heat Pump (Unidad Exterior)"
        dev_custom.name_by_user = "My Custom Name"

        # Modern English device (should NOT be changed)
        dev_en = MagicMock()
        dev_en.id = "dev_6"
        dev_en.name = "GeniaAir Max ES 15 (Outdoor Unit)"
        dev_en.name_by_user = None

        devices = [
            dev_outdoor,
            dev_controller,
            dev_hydraulic,
            dev_thermostat,
            dev_custom,
            dev_en,
        ]

        with (
            patch.object(dr, "async_get", return_value=mock_dev_reg),
            patch.object(dr, "async_entries_for_config_entry", return_value=devices),
        ):
            _async_migrate_legacy_device_names(hass, entry)

            mock_dev_reg.async_update_device.assert_any_call(
                "dev_1", name="GeniaAir Max ES 15 (Outdoor Unit)"
            )
            mock_dev_reg.async_update_device.assert_any_call(
                "dev_2", name="MiPro Sense (Climate Controller)"
            )
            mock_dev_reg.async_update_device.assert_any_call(
                "dev_3", name="HPIM 7 230V (Hydraulic Interface)"
            )
            mock_dev_reg.async_update_device.assert_any_call(
                "dev_4", name="MiPro Sense (Wireless Thermostat)"
            )
            self.assertEqual(mock_dev_reg.async_update_device.call_count, 4)

    def test_event_and_listener_callbacks_run_on_event_loop(self) -> None:
        """Ensure HA timer/MQTT/listener hooks never dispatch sync functions to the executor."""
        hook_arg_index = {
            "async_track_time_interval": 1,
            "async_call_later": 2,
            "async_subscribe": 2,
            "async_add_listener": 2,
        }
        violations: list[str] = []

        for py_path in sorted(glob.glob(os.path.join(self.component_dir, "*.py"))):
            with open(py_path, encoding="utf-8") as fp:
                tree = ast.parse(fp.read(), filename=py_path)

            defs: dict[str, tuple[int, bool, bool]] = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    has_callback_dec = any(
                        (isinstance(dec, ast.Name) and dec.id == "callback")
                        or (isinstance(dec, ast.Attribute) and dec.attr == "callback")
                        for dec in node.decorator_list
                    )
                    defs[node.name] = (
                        node.lineno,
                        isinstance(node, ast.AsyncFunctionDef),
                        has_callback_dec,
                    )

            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn_name = (
                    node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else getattr(node.func, "id", None)
                )
                if fn_name not in hook_arg_index:
                    continue
                idx = hook_arg_index[fn_name]
                if len(node.args) <= idx:
                    continue
                target_arg = node.args[idx]
                target_name = (
                    target_arg.attr
                    if isinstance(target_arg, ast.Attribute)
                    else getattr(target_arg, "id", None)
                )
                if not target_name or target_name not in defs:
                    continue
                lineno, is_async, has_callback_dec = defs[target_name]
                if not is_async and not has_callback_dec:
                    rel = os.path.relpath(py_path, self.root_dir)
                    violations.append(
                        f"{rel}:{node.lineno} passes sync '{target_name}' (defined line {lineno}) "
                        f"to {fn_name} without @callback"
                    )

        self.assertEqual(violations, [], "\n".join(violations))

    def test_pr660_hw5103_and_setmode_fixes_in_csvs(self) -> None:
        """Verify verified PR #660 fixes stay intact across HMU/VWZIO/controller CSVs."""
        vaillant_dir = os.path.join(self.root_dir, "ebusd-configuration", "vaillant")

        # 1. SetMode hwcflowtempdesired must use D1C (0.5 C steps), not UCH
        for fname in (
            "08.hmu.csv",
            "08.hmu.HW5103.csv",
            "08.hmux0.csv",
            "76.vwz.csv",
            "76.vwzio.csv",
            "76.vwzio.HW0504.csv",
        ):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                setmode_lines = [
                    line for line in fp if ",SetMode," in line and ",b510,00," in line
                ]
            self.assertGreater(len(setmode_lines), 0, f"No SetMode row in {fname}")
            for row in setmode_lines:
                self.assertIn(
                    "hwcflowtempdesired,,D1C,,°C",
                    row,
                    f"hwcflowtempdesired must be D1C in {fname}",
                )

        # 2. HMU HW=5103 superheat/subcooling target registers match Vaillant EU Data Act
        #    (a80e = Target superheating, ac0e = Target subcooling; see upstream #690)
        for fname in ("08.hmu.csv", "08.hmu.HW5103.csv"):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                content = fp.read()
            self.assertIn(
                "RunDataSuperheatTarget,",
                content,
            )
            self.assertIn("540200a80e", content)
            self.assertIn("540200ac0e", content)
            for line in content.splitlines():
                if ",RunDataSuperheatTarget," in line:
                    self.assertIn(",540200a80e,", line)
                elif ",RunDataSubcoolingTarget," in line:
                    self.assertIn(",540200ac0e,", line)
                elif ",HwcOperatingMode," in line:
                    self.assertIn(",UIN,0=eco;1=normal;2=balance,", line)
            self.assertIn(",Status07,", content)
            self.assertIn(",StatusHistory,", content)
            self.assertIn(",EEVSteps,", content)
            self.assertIn(",RunDataBuildingCircuitFlow,", content)
            self.assertIn(",LpcPowerLimit,", content)
            self.assertIn(",LpcNominalPowerRange,", content)
            self.assertIn("272=building_circuit_head_limit_active;", content)

        with open(os.path.join(vaillant_dir, "08.hmux0.csv"), encoding="utf-8") as fp:
            self.assertIn("272=building_circuit_head_limit_active;", fp.read())

        # 3. Controller CSVs expose passive GatewayLpcSignal (b531 03) without AppSessionStatus (b531 0301) clash
        #    and include on-demand r;u solar thermal registers (ref #18)
        with open(os.path.join(vaillant_dir, "15.ctlv2.csv"), encoding="utf-8") as fp:
            ctl_content = fp.read()
        self.assertIn(",GatewayLpcSignal,", ctl_content)
        self.assertIn(",b531,03,", ctl_content)
        self.assertNotIn(",AppSessionStatus,", ctl_content)
        for solar_row in (
            "r;u,,,FM5Config,",
            "r;u,,,SolarFlowRate,",
            "r;u,,,SolarPump,",
            "r;u,,,SolarCollectorTemp,",
            "r;u,,,SolarYieldTemp,",
            "r;u,,,SolarPumpHours,",
            "r;u,,,SolarCylinder1TempMax,",
        ):
            self.assertIn(solar_row, ctl_content)
        for line in ctl_content.splitlines():
            if ",SolarPump," in line:
                self.assertIn(",b524,020004000800,", line)
                self.assertIn(",UCH,0=off;1=on,", line)

        # 4. Passive f6.netx2.csv shipped for VR 921 (NETX2) gateways
        netx2_path = os.path.join(vaillant_dir, "f6.netx2.csv")
        self.assertTrue(os.path.exists(netx2_path), "f6.netx2.csv missing")
        with open(netx2_path, encoding="utf-8") as fp:
            netx2_lines = [
                line.strip()
                for line in fp
                if line.strip() and not line.startswith(("#", "*", "type,"))
            ]
        self.assertGreater(len(netx2_lines), 0)
        for line in netx2_lines:
            self.assertTrue(
                line.startswith("u,f6,"),
                f"f6.netx2.csv must contain only passive u,f6 rules: {line}",
            )

        # 5. Passive 76.vwzio*.csv SecondaryCircuitStatus (b512,0f) decodes SG Ready / EVU bitmask
        for fname in ("76.vwzio.csv", "76.vwzio.HW0504.csv"):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                vwz_content = fp.read()
            self.assertIn(",b512,0f,", vwz_content)
            self.assertIn(
                "sg_ready_status,,UCH,0=normal;1=pv_boost;2=evu_lock;3=evu_lock_pv_boost,",
                vwz_content,
            )
            self.assertIn(",StationState,", vwz_content)
            self.assertIn(",b512,0f0613,", vwz_content)

    def test_vrc700_csv_rules_and_upstream_coexistence(self) -> None:
        """Verify 15.700.csv adheres to VRC 700 bus captures, has zero 720-only entries, and coexists with upstream."""
        from custom_components.arotherm_genia_ebusd.controller_profiles import (
            VRC720_ONLY_REGISTERS,
        )

        csv_path = os.path.join(
            self.root_dir, "ebusd-configuration", "vaillant", "15.700.csv"
        )
        self.assertTrue(os.path.isfile(csv_path), "vaillant/15.700.csv missing")
        with open(csv_path, "rb") as fp:
            raw_bytes = fp.read()
        self.assertNotIn(b"\r\n", raw_bytes, "15.700.csv must use Unix LF")

        text = raw_bytes.decode("utf-8")
        read_msgs: dict[str, tuple[str, str]] = {}
        write_msgs: dict[str, tuple[str, str]] = {}
        all_names: set[str] = set()

        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith(("#", "*", "type,")):
                continue
            parts = next(iter(csv.reader([line])))
            cmd_type = parts[0].strip()
            name = parts[3].strip()
            pbsb = parts[7].strip().lower()
            msg_id = parts[8].strip().lower()

            # Zero b555 protocol definitions allowed in 15.700.csv
            self.assertNotEqual(
                pbsb, "b555", f"15.700.csv:{line_no} must not contain b555 ({name})"
            )
            # Zero VRC 720-only registers allowed
            self.assertNotIn(
                name,
                VRC720_ONLY_REGISTERS,
                f"15.700.csv:{line_no} contains VRC 720-only register {name}",
            )
            # No [SW>=0417] guard on HwcLegionellaDay/Time (confirmed working on SW=0110)
            if name in ("HwcLegionellaDay", "HwcLegionellaTime"):
                self.assertFalse(
                    cmd_type.startswith("["),
                    f"15.700.csv:{line_no} must not gate {name} with firmware condition",
                )

            all_names.add(name)
            if cmd_type.startswith("w"):
                write_msgs[name] = (pbsb, msg_id)
            else:
                read_msgs[name] = (pbsb, msg_id)

        # Verified write instance 0xff fixes (#29 telegram_rama1981.db)
        self.assertEqual(write_msgs.get("HwcSFMode"), ("b524", "020101ff0d00"))
        for idx, day in enumerate(
            (
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            )
        ):
            self.assertEqual(
                write_msgs.get(f"HwcTimer_{day}"),
                ("b524", f"0401ff010{idx}"),
            )

        # Verified VRC 700 additions & upstream coexistence
        self.assertEqual(read_msgs.get("RoomHumidity"), ("b524", "060009010700"))
        self.assertEqual(
            read_msgs.get("SystemOperatingState"), ("b524", "020000004800")
        )
        self.assertEqual(read_msgs.get("GatewayLpcSignal"), ("b531", "03"))
        for required_name in (
            "Z1DayTemp",
            "Z2DayTemp",
            "Z3DayTemp",
            "ManualCooling",
            "HolidayStartPeriod",
            "HolidayEndPeriod",
            "Z1Status",
            "Z2Status",
            "Z3Status",
            "Z1CoolingTempDesired",
            "Z2CoolingTempDesired",
            "Z3CoolingTempDesired",
            "Z1TimeSlotActive",
            "Z2TimeSlotActive",
            "Z3TimeSlotActive",
            "Z1CoolingTimeSlotActive",
            "Z2CoolingTimeSlotActive",
            "Z3CoolingTimeSlotActive",
            "Hc1CircuitType",
            "Hc2CircuitType",
            "Hc3CircuitType",
            "HwcLegionellaDay",
            "HwcLegionellaTime",
            "Z1Timer_Monday",
            "Z1CoolingTimer_Monday",
            "CcTimer_Monday",
            "NoiseReductionTimer_Monday",
            # Upstream secondary coexistence registers
            "BankHolidayStartPeriod",
            "HwcHolidayStartPeriod",
            "TariffTimer_Monday",
            "VentilationTimer_Monday",
            "OpModeVentilation",
            "HwcEnabled",
        ):
            self.assertIn(
                required_name,
                all_names,
                f"15.700.csv missing required register {required_name}",
            )

        # 15.b7s.csv (Saunier Duval MiPro R, ID=B7S00) must be byte-for-byte identical to 15.700.csv
        b7s_path = os.path.join(
            self.root_dir, "ebusd-configuration", "vaillant", "15.b7s.csv"
        )
        self.assertTrue(os.path.isfile(b7s_path), "vaillant/15.b7s.csv missing")
        with open(b7s_path, "rb") as fp:
            self.assertEqual(
                raw_bytes,
                fp.read(),
                "15.b7s.csv must be byte-for-byte identical to 15.700.csv",
            )

        # Upstream #740 (BCD Errorhistory) & #760 (variable-length STR:* names)
        self.assertIn("time,,BTM,", text)
        self.assertIn("date,,BDA:3,", text)
        self.assertNotIn("time,,VTM,", text)
        for name_reg in (
            "Installer1",
            "Installer2",
            "PhoneNumber1",
            "PhoneNumber2",
            "Z1Shortname",
            "Z1Name1",
            "Z1Name2",
            "Z2Shortname",
            "Z2Name1",
            "Z2Name2",
            "Z3Shortname",
            "Z3Name1",
            "Z3Name2",
        ):
            self.assertIn(f"r;u,,,{name_reg},", text)
            matched = [
                line
                for line in text.splitlines()
                if line.startswith(f"r;u,,,{name_reg},")
            ]
            self.assertTrue(
                matched and ",STR:*," in matched[0], f"{name_reg} must use STR:*"
            )

    def test_upstream_hmu_status_codes_bcd_errorhistory_and_hw5103_additions(
        self,
    ) -> None:
        """Verify #754 HMUStatusCode fixes, #740 controller BCD Errorhistory, and #745/#775 HMU registers."""
        vaillant_dir = os.path.join(self.root_dir, "ebusd-configuration", "vaillant")

        for fname in ("08.hmux0.csv", "08.hmu.csv", "08.hmu.HW5103.csv"):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                content = fp.read()
            self.assertIn("285=compressor_outlet_temp_too_low;", content, fname)
            self.assertNotIn("285=compressor_outlet_temp_too_high;", content, fname)
            self.assertIn("289=current_limit_active;", content, fname)
            self.assertNotIn("289=current_limt_active;", content, fname)
            for code_token in (
                "173=utility_supply_lockout;",
                "176=external_power_limitation_active;",
                "203=actuator_test_active;",
                "212=system_controller_connection_lost;",
                "273=building_circuit_flow_temp_too_low;",
                "276=building_circuit_lockout_contact_open;",
                "290=compressor_start_delay_active;",
            ):
                self.assertIn(code_token, content, f"{fname} missing {code_token}")

        for fname in ("08.hmu.csv", "08.hmu.HW5103.csv"):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                content = fp.read()
            for token in (
                "r;u,,,RunDataHwcOperationMode,",
                "r;u,,,RunDataBackupHeaterFlowSetpoint,",
                "r;u,,,MaxResidualHeadSetting,",
                "r;u,,,BuildingPumpConfigHeating,",
                "r;u,,,RunDataMaintenanceList,",
                "r;u,,,RunDataEmergencyList,",
                "r;u,,,RunDataFaultList,",
                "u,,,RegisterAvailability,",
                "r;u,,,RunDataWaterPressure,",
                "r;u,,,RunDataSuperheatTarget,",
                "r;u,,,RunDataSubcoolingTarget,",
                "r;u,,,RunDataInverterCurrentLimit,",
            ):
                self.assertIn(token, content, f"{fname} missing {token}")

        # Verify #715 passive dated b516 decoders across all outdoor & hydraulic CSVs
        for fname in (
            "08.hmux0.csv",
            "08.hmu.csv",
            "08.hmu.HW5103.csv",
            "76.vwzio.csv",
            "76.vwzio.HW0504.csv",
            "76.vwz.csv",
        ):
            with open(os.path.join(vaillant_dir, fname), encoding="utf-8") as fp:
                content = fp.read()
            for passive_b516 in (
                "u,,,StatEnergySumTotal,",
                "u,,,StatEnergySumDay,",
                "u,,,StatEnergySumMonth,",
                "u,,,StatEnergySumYear,",
            ):
                self.assertIn(passive_b516, content, f"{fname} missing {passive_b516}")

        # Verify #708 passive broadcast OutsideTempAvg (b516/04)
        with open(
            os.path.join(self.root_dir, "ebusd-configuration", "broadcast.csv"),
            encoding="utf-8",
        ) as fp:
            bc_text = fp.read()
        self.assertIn("u,Broadcast,,OutsideTempAvg,", bc_text)
        self.assertIn(",fe,b516,04,temp,,D2B,,°C,", bc_text)

        with open(os.path.join(vaillant_dir, "15.bass3.csv"), encoding="utf-8") as fp:
            bass3_text = fp.read()
        self.assertIn("Errorhistory,", bass3_text)
        self.assertIn("time,,BTM,", bass3_text)
        self.assertIn("date,,BDA:3,", bass3_text)
        self.assertNotIn("time,,VTM,", bass3_text)


if __name__ == "__main__":
    unittest.main()
