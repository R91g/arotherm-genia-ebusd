"""Unit tests validating the eBUSd CSV installer/updater shell script."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "install_ebusd_csvs.sh"
CSV_ROOT = REPO_ROOT / "ebusd-configuration"


def _find_posix_sh() -> str | None:
    """Return path to a POSIX sh executable (Linux/macOS or Git Bash on Windows)."""
    found = shutil.which("sh")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Git\usr\bin\sh.exe",
        r"C:\Program Files\Git\bin\sh.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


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

    def test_no_deprecated_supervisor_token_tcp_call(self) -> None:
        """Issue #41: installer must not call http://supervisor/ with SUPERVISOR_TOKEN over TCP."""
        content = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertNotIn("SUPERVISOR_TOKEN", content)
        self.assertNotIn("http://supervisor/", content)
        self.assertNotIn("discover_supervisor_ebusd_hosts", content)

    def test_installer_http_error_and_legacy_404_semantics(self) -> None:
        """Verify POSIX syntax and exact handling of expected 404, unexpected 404, HTTP 5xx, timeout, and retry recovery."""
        sh_exe = _find_posix_sh()
        if not sh_exe:
            self.skipTest("No POSIX sh binary available")

        # 0. Strict POSIX sh -n syntax check
        syntax = subprocess.run(
            [sh_exe, "-n", SCRIPT_PATH.as_posix()],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        def _run_case(
            *,
            ref: str,
            fail_file: str,
            mode: str,
            dry_run: bool = False,
        ) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
            tmp_dir = Path(tempfile.mkdtemp(prefix="ebusd_csv_test_"))
            bin_dir = tmp_dir / "bin"
            bin_dir.mkdir()
            target_dir = tmp_dir / "target"
            target_dir.mkdir()
            attempts_file = tmp_dir / "attempts.log"

            def _to_sh_path(p: Path) -> str:
                raw = p.as_posix()
                if len(raw) >= 2 and raw[1] == ":":
                    return f"/{raw[0].lower()}{raw[2:]}"
                return raw

            attempts_sh = _to_sh_path(attempts_file)
            csv_root_sh = _to_sh_path(CSV_ROOT)
            bin_dir_sh = _to_sh_path(bin_dir)

            # Fake POSIX curl script that reads real repo CSVs on 200 and simulates failures for fail_file
            fake_curl = bin_dir / "curl"
            fake_curl.write_text(
                f"""#!/usr/bin/env sh
out=""
url=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -w|--connect-timeout|--max-time) shift 2 ;;
        -*) shift ;;
        *) url="$1"; shift ;;
    esac
done
case "$url" in
    *"/{fail_file}")
        echo "attempt" >> "{attempts_sh}"
        count=$(wc -l < "{attempts_sh}" | tr -d ' ')
        case "{mode}" in
            404)
                printf "404"
                exit 0
                ;;
            503)
                printf "503"
                exit 0
                ;;
            timeout)
                printf "000"
                exit 28
                ;;
            flaky_503)
                if [ "$count" -lt 2 ]; then
                    printf "503"
                    exit 0
                fi
                ;;
        esac
        ;;
esac
rel="${{url#*/ebusd-configuration/}}"
src="{csv_root_sh}/${{rel}}"
if [ -f "$src" ]; then
    cp "$src" "$out"
    printf "200"
    exit 0
fi
printf "404"
exit 0
""",
                encoding="utf-8",
                newline="\n",
            )
            fake_curl.chmod(fake_curl.stat().st_mode | stat.S_IXUSR)

            env = os.environ.copy()
            env["CSV_INSTALLER_RETRY_DELAY"] = "0"
            script_args = [
                _to_sh_path(SCRIPT_PATH),
                "-v",
                ref,
                "-d",
                _to_sh_path(target_dir),
            ]
            if dry_run:
                script_args.append("--dry-run")
            proc = subprocess.run(
                [
                    sh_exe,
                    "-c",
                    'PATH="$1:/usr/bin:$PATH"; export PATH; shift; exec "$@"',
                    "sh",
                    bin_dir_sh,
                    sh_exe,
                    *script_args,
                ],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            return proc, target_dir, attempts_file

        # 1. Expected 404 on legacy tag (v1.4.1) for vaillant/76.vwz.csv -> skipped cleanly, installs remaining 20
        proc, target_dir, attempts = _run_case(
            ref="v1.4.1", fail_file="vaillant/76.vwz.csv", mode="404"
        )
        try:
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("[skipped]   vaillant/76.vwz.csv", proc.stdout)
            self.assertFalse((target_dir / "vaillant" / "76.vwz.csv").exists())
            self.assertTrue((target_dir / "broadcast.csv").is_file())
            self.assertEqual(len(attempts.read_text(encoding="utf-8").splitlines()), 1)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 2. Unexpected 404 on v1.5.0 for vaillant/76.vwz.csv -> MUST fail without modifying target_dir
        proc, target_dir, attempts = _run_case(
            ref="v1.5.0", fail_file="vaillant/76.vwz.csv", mode="404"
        )
        try:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("HTTP 404", proc.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])
            # 404 must not waste retries
            self.assertEqual(len(attempts.read_text(encoding="utf-8").splitlines()), 1)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 3. HTTP 503 on optional CSV (even on legacy tag v1.4.1!) -> retries 3 times and aborts without writing
        proc, target_dir, attempts = _run_case(
            ref="v1.4.1", fail_file="vaillant/76.vwz.csv", mode="503"
        )
        try:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("HTTP 503", proc.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])
            self.assertEqual(len(attempts.read_text(encoding="utf-8").splitlines()), 3)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 4. Network timeout (curl exit 28) on optional CSV -> retries 3 times and aborts without writing
        proc, target_dir, attempts = _run_case(
            ref="v1.5.0", fail_file="vaillant/26.vr_71.csv", mode="timeout"
        )
        try:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("network error or timeout", proc.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])
            self.assertEqual(len(attempts.read_text(encoding="utf-8").splitlines()), 3)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 5. Transient 503 on first try recovers cleanly on retry 2 and installs all 24 CSVs
        proc, target_dir, attempts = _run_case(
            ref="v1.5.0", fail_file="vaillant/76.vwz.csv", mode="flaky_503"
        )
        try:
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertEqual(len(attempts.read_text(encoding="utf-8").splitlines()), 2)
            installed = list(target_dir.rglob("*.csv"))
            self.assertEqual(len(installed), 24)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 6. Confirmed 404 on legacy tags (v1.4.1, v1.5.0-beta.8, v1.5.0) for vaillant/15.700.csv -> skipped cleanly
        for legacy_ref in ("v1.4.1", "v1.5.0-beta.8", "v1.5.0"):
            proc, target_dir, attempts = _run_case(
                ref=legacy_ref, fail_file="vaillant/15.700.csv", mode="404"
            )
            try:
                self.assertEqual(
                    proc.returncode, 0, f"{legacy_ref}: {proc.stderr}{proc.stdout}"
                )
                self.assertIn("[skipped]   vaillant/15.700.csv", proc.stdout)
                self.assertFalse((target_dir / "vaillant" / "15.700.csv").exists())
                self.assertEqual(len(list(target_dir.rglob("*.csv"))), 23)
            finally:
                shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 7. Unexpected 404 on v1.6.0 and main for vaillant/15.700.csv -> MUST fail without modifying target_dir
        for modern_ref in ("v1.6.0", "main"):
            proc, target_dir, attempts = _run_case(
                ref=modern_ref, fail_file="vaillant/15.700.csv", mode="404"
            )
            try:
                self.assertNotEqual(proc.returncode, 0, modern_ref)
                self.assertIn("HTTP 404", proc.stderr)
                self.assertEqual(list(target_dir.iterdir()), [])
            finally:
                shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 8. Confirmed 404 on v1.6.0-beta.2 for vaillant/15.b7s.csv -> skipped cleanly; on main -> MUST fail
        proc, target_dir, attempts = _run_case(
            ref="v1.6.0-beta.2", fail_file="vaillant/15.b7s.csv", mode="404"
        )
        try:
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("[skipped]   vaillant/15.b7s.csv", proc.stdout)
            self.assertFalse((target_dir / "vaillant" / "15.b7s.csv").exists())
            self.assertEqual(len(list(target_dir.rglob("*.csv"))), 23)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        proc, target_dir, attempts = _run_case(
            ref="main", fail_file="vaillant/15.b7s.csv", mode="404"
        )
        try:
            self.assertNotEqual(proc.returncode, 0, "main")
            self.assertIn("HTTP 404", proc.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        # 9. Confirmed 404 on v1.6.0-beta.2 for vaillant/a2.big00.csv -> skipped cleanly; on main -> MUST fail
        proc, target_dir, attempts = _run_case(
            ref="v1.6.0-beta.2", fail_file="vaillant/a2.big00.csv", mode="404"
        )
        try:
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("[skipped]   vaillant/a2.big00.csv", proc.stdout)
            self.assertFalse((target_dir / "vaillant" / "a2.big00.csv").exists())
            self.assertEqual(len(list(target_dir.rglob("*.csv"))), 23)
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

        proc, target_dir, attempts = _run_case(
            ref="main", fail_file="vaillant/a2.big00.csv", mode="404"
        )
        try:
            self.assertNotEqual(proc.returncode, 0, "main")
            self.assertIn("HTTP 404", proc.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])
        finally:
            shutil.rmtree(target_dir.parent, ignore_errors=True)

    def test_csv_install_one_liner_pins_script_and_data_ref_on_prereleases(
        self,
    ) -> None:
        """Both pre-release and stable versions pin script URL and -v flag to the exact tag; empty version falls back to main."""
        import setup_mocks  # noqa: F401

        from custom_components.arotherm_genia_ebusd.const import (
            build_csv_install_command,
        )

        beta_cmd = build_csv_install_command("1.5.0-beta.7")
        self.assertIn("/v1.5.0-beta.7/scripts/install_ebusd_csvs.sh", beta_cmd)
        self.assertIn("-v v1.5.0-beta.7", beta_cmd)

        stable_cmd = build_csv_install_command("1.5.0")
        self.assertIn("/v1.5.0/scripts/install_ebusd_csvs.sh", stable_cmd)
        self.assertIn("-v v1.5.0", stable_cmd)

        fallback_cmd = build_csv_install_command("")
        self.assertIn("/main/scripts/install_ebusd_csvs.sh", fallback_cmd)
        self.assertNotIn("-v ", fallback_cmd)

    def test_installer_security_hardening_ref_api_failclosed_and_symlinks(
        self,
    ) -> None:
        """Verify SUP-02..05/08: ref validation, bare SemVer normalization, API fail-closed, symlink rejection."""
        sh_exe = _find_posix_sh()
        if not sh_exe:
            self.skipTest("No POSIX sh binary available")

        def _to_sh_path(p: Path) -> str:
            raw = p.as_posix()
            if len(raw) >= 2 and raw[1] == ":":
                return f"/{raw[0].lower()}{raw[2:]}"
            return raw

        tmp_dir = Path(tempfile.mkdtemp(prefix="ebusd_csv_sec_"))
        try:
            bin_dir = tmp_dir / "bin"
            bin_dir.mkdir()
            target_dir = tmp_dir / "target"
            target_dir.mkdir()
            url_log = tmp_dir / "urls.log"

            fake_curl = bin_dir / "curl"
            fake_curl.write_text(
                f"""#!/usr/bin/env sh
out=""
url=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -w|--connect-timeout|--max-time) shift 2 ;;
        -*) shift ;;
        *) url="$1"; shift ;;
    esac
done
printf '%s\\n' "$url" >> "{_to_sh_path(url_log)}"
case "$url" in
    *api.github.com*)
        exit 22
        ;;
esac
rel="${{url#*/ebusd-configuration/}}"
src="{_to_sh_path(CSV_ROOT)}/${{rel}}"
if [ -f "$src" ] && [ -n "$out" ]; then
    cp "$src" "$out"
    printf "200"
    exit 0
fi
printf "404"
exit 0
""",
                encoding="utf-8",
                newline="\n",
            )
            fake_curl.chmod(fake_curl.stat().st_mode | stat.S_IXUSR)

            env = os.environ.copy()
            env["CSV_INSTALLER_RETRY_DELAY"] = "0"

            def _run(extra_args: list[str]) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        sh_exe,
                        "-c",
                        'PATH="$1:/usr/bin:$PATH"; export PATH; shift; exec "$@"',
                        "sh",
                        _to_sh_path(bin_dir),
                        sh_exe,
                        _to_sh_path(SCRIPT_PATH),
                        "-d",
                        _to_sh_path(target_dir),
                        *extra_args,
                    ],
                    capture_output=True,
                    text=True,
                    env=env,
                    check=False,
                )

            # 1. Invalid refs (path traversal, query, fragment, spaces) must abort before downloading
            for bad_ref in ("../other/repo", "main?foo=bar", "main#frag", "bad ref"):
                proc = _run(["-v", bad_ref])
                self.assertNotEqual(proc.returncode, 0, bad_ref)
                self.assertIn("Invalid git ref", proc.stderr, bad_ref)

            # 2. Fail closed when GitHub releases/latest API fails (no silent fallback to main)
            proc_api = _run([])
            self.assertNotEqual(proc_api.returncode, 0)
            self.assertIn("Refusing to silently fall back to 'main'", proc_api.stderr)
            self.assertEqual(list(target_dir.iterdir()), [])

            # 3. Bare SemVer tag (1.5.0) is normalized to v1.5.0
            proc_norm = _run(["-v", "1.5.0"])
            self.assertEqual(
                proc_norm.returncode, 0, proc_norm.stderr + proc_norm.stdout
            )
            self.assertIn(
                "/v1.5.0/ebusd-configuration/broadcast.csv",
                url_log.read_text(encoding="utf-8"),
            )

            # 4. Symlink at target file is rejected without modifying its target
            secret_file = tmp_dir / "outside_secret.txt"
            secret_file.write_text("DO_NOT_TOUCH", encoding="utf-8")
            broadcast_dest = target_dir / "broadcast.csv"
            broadcast_dest.unlink()
            try:
                broadcast_dest.symlink_to(secret_file)
                symlink_supported = True
            except OSError:
                symlink_supported = False
            if symlink_supported:
                proc_sym = _run(["-v", "v1.5.0"])
                self.assertNotEqual(proc_sym.returncode, 0)
                self.assertIn("symbolic link", proc_sym.stderr)
                self.assertEqual(
                    secret_file.read_text(encoding="utf-8"), "DO_NOT_TOUCH"
                )

            # 5. Auto-update blueprint validates installed_version against SemVer regex and normalizes 'v'
            bp_text = (
                REPO_ROOT / "blueprints" / "automation" / "ebusd_csv_auto_update.yaml"
            ).read_text(encoding="utf-8")
            self.assertIn("installed_version_valid", bp_text)
            self.assertIn("installed_version_raw.startswith('v')", bp_text)
            self.assertIn("Invalid installed_version tag rejected", bp_text)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
