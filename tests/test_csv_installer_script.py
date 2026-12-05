"""Unit tests validating the eBUSd CSV installer/updater shell script."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "install_ebusd_csvs.sh"
CSV_ROOT = REPO_ROOT / "ebusd-configuration"


class TestCsvInstallerScript(unittest.TestCase):
    """Verify scripts/install_ebusd_csvs.sh stays in sync with ebusd-configuration/."""

    def test_script_exists_with_lf_line_endings_and_posix_shebang(self) -> None:
        self.assertTrue(SCRIPT_PATH.is_file(), "scripts/install_ebusd_csvs.sh missing")
        raw = SCRIPT_PATH.read_bytes()
        self.assertNotIn(
            b"\r\n",
            raw,
            "Shell script must use Unix LF line endings (not CRLF)",
        )
        first_line = raw.splitlines()[0].decode("utf-8")
        self.assertEqual(first_line, "#!/usr/bin/env sh")

    def test_csv_file_list_matches_repository_exactly(self) -> None:
        content = SCRIPT_PATH.read_text(encoding="utf-8")
        match = re.search(r'^CSV_FILES="\n(.*?)\n"$', content, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(match, "Could not locate CSV_FILES block in script")
        assert match is not None

        script_files = sorted(
            line.strip() for line in match.group(1).splitlines() if line.strip()
        )
        repo_files = sorted(
            p.relative_to(CSV_ROOT).as_posix() for p in CSV_ROOT.rglob("*.csv")
        )
        self.assertEqual(
            script_files,
            repo_files,
            "CSV_FILES in scripts/install_ebusd_csvs.sh is out of sync with ebusd-configuration/",
        )

    def test_all_listed_csvs_pass_script_header_validation(self) -> None:
        for csv_file in sorted(CSV_ROOT.rglob("*.csv")):
            text = csv_file.read_text(encoding="utf-8")
            self.assertTrue(
                re.search(r"^type,circuit,", text, re.MULTILINE),
                f"{csv_file.name} does not contain the 'type,circuit,' header expected by validate_csv()",
            )

    def test_reload_candidates_include_multiple_ha_addons_without_hardcoding_share_slug(
        self,
    ) -> None:
        content = SCRIPT_PATH.read_text(encoding="utf-8")
        # /share/ebusd-configuration must not hardcode a single add-on slug
        share_block = re.search(
            r'if \[ -d "/share/ebusd-configuration" \]; then(.*?)fi',
            content,
            re.DOTALL,
        )
        self.assertIsNotNone(share_block)
        assert share_block is not None
        self.assertNotIn("b4d7ad18_ebusd", share_block.group(1))

        # Both known HA eBUSd add-on hostnames + generic fallbacks must be tried
        for host in (
            "b4d7ad18-ebusd",
            "2ad9b828-ebusd",
            "local-ebusd",
            "ebusd",
            "127.0.0.1",
        ):
            self.assertIn(
                f'add_reload_candidate "{host}"',
                content,
                f"Expected reload fallback candidate {host!r} in install_ebusd_csvs.sh",
            )

    def test_detects_both_app_configs_and_addon_configs(self) -> None:
        """HA 2026+ official Terminal & SSH mounts /app_configs while legacy/community SSH mounts /addon_configs."""
        content = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertIn("for configs_root in /app_configs /addon_configs; do", content)
        self.assertIn(
            "/share/*|/app_configs/*|/addon_configs/*) is_ha_env=1 ;;", content
        )
        self.assertIn(
            "Checked: /app_configs/*_ebusd, /addon_configs/*_ebusd, /share/ebusd-configuration, and /etc/ebusd.",
            content,
        )


if __name__ == "__main__":
    unittest.main()
