"""Exercise the capture and lock command lines with local publisher fixtures."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/snapshot.py"
NIGHTLY = "https://github.com/wezterm/wezterm/releases/download/nightly"
RELEASES = "https://github.com/cgraf78/wezterm-builds/releases/download"
ARCH_MIRROR = "https://geo.mirror.pkgbuild.com/extra/os/x86_64"
BASE_TAG = "snapshot-20261121"
TAG = "snapshot-20261122-2"
OLD_VERSION = "20261112-061903-ce8e6b14"
NEW_VERSION = "20261121-002403-ee6f3044"
ARCH_VERSION = "20260716-195552-76b606ec"
ARCH_PACKAGE = "wezterm-20240203.110809.5046fc22.r869.g76b606ec5-4-x86_64.pkg.tar.zst"
OLD_SHA256 = "0" * 64
RPM_NAMES = ("wezterm", "wezterm-common", "wezterm-gui", "wezterm-mux-server")

FAKE_COMMAND = r"""
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
command = sys.argv[2]
args = sys.argv[3:]
state = json.loads((root / "state.json").read_text())
if command != "gh":
    assert "GH_TOKEN" not in os.environ and "GITHUB_TOKEN" not in os.environ
if command == "gh":
    assert args == ["api", "repos/wezterm/wezterm/releases/tags/nightly"], args
    print(json.dumps({"assets": state["assets"]}))
elif command == "curl":
    assert args[0] == "--disable", args
    urls = [arg for arg in args if arg.startswith("https://")]
    content = (root / "assets" / state["downloads"][urls[0]]).read_bytes()
    destination_flag = "--output" if "--output" in args else "-o"
    Path(args[args.index(destination_flag) + 1]).write_bytes(content)
else:
    print(state["metadata"][Path(args[-1]).name])
"""


class SnapshotTest(unittest.TestCase):
    """Run the actual CLI and substitute only the external tool boundaries."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.commands = self.root / "bin"
        self.commands.mkdir()
        tool = self.root / "fake_commands.py"
        tool.write_text(FAKE_COMMAND, encoding="utf-8")
        for command in ("gh", "curl", "dpkg-deb", "rpm"):
            wrapper = self.commands / command
            wrapper.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{tool}" "{self.root}" {command} "$@"\n',
                encoding="utf-8",
            )
            wrapper.chmod(0o755)
        self.manifest = self.root / "previous.lock"
        self.output = self.root / "published"
        self.state = {"assets": [], "downloads": {}, "metadata": {}}
        self.rows = []
        # Every capture seeds the required Windows target, so the upstream
        # fixture always lists it even when the base manifest predates it.
        self.windows_row = self.add_windows_upstream()

    def cli(self, *args):
        self.manifest.write_text("\n".join(self.rows) + "\n", encoding="utf-8")
        (self.root / "state.json").write_text(json.dumps(self.state), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env={
                **os.environ,
                "PATH": str(self.commands) + os.pathsep + os.environ["PATH"],
                "GH_TOKEN": "fixture-only",
                "GITHUB_TOKEN": "fixture-only",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def capture(self, *extra):
        return self.cli(
            "capture",
            "--base-manifest",
            str(self.manifest),
            "--base-tag",
            BASE_TAG,
            "--tag",
            TAG,
            "--output",
            str(self.output),
            *extra,
        )

    def add_windows_upstream(self, entries=None):
        basename = "WezTerm-windows-nightly.zip"
        url = f"{NIGHTLY}/{basename}"
        artifact = self.assets / basename
        if entries is None:
            entries = [
                f"WezTerm-windows-{NEW_VERSION}/wezterm.exe",
                f"WezTerm-windows-{NEW_VERSION}/wezterm-gui.exe",
            ]
        with zipfile.ZipFile(artifact, "w") as archive:
            for entry in entries:
                archive.writestr(entry, b"executable fixture")
        checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.state["assets"] = [
            asset for asset in self.state["assets"] if asset["name"] != basename
        ]
        self.state["assets"].append(
            {"name": basename, "browser_download_url": url,
             "digest": f"sha256:{checksum}"}
        )
        self.state["downloads"][url] = basename
        return f"windows-x86_64 {NEW_VERSION} {checksum} {url}"

    def add_nightly(self, target, basename, metadata=None):
        url = f"{NIGHTLY}/{basename}"
        artifact = self.assets / basename
        if basename.endswith(".zip"):
            with zipfile.ZipFile(artifact, "w") as archive:
                for executable in ("wezterm", "wezterm-gui"):
                    archive.writestr(
                        f"WezTerm-macos-{NEW_VERSION}/WezTerm.app/Contents/MacOS/{executable}",
                        b"executable fixture",
                    )
        else:
            artifact.write_bytes(b"published archive fixture")
        checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
        self.rows.append(f"{target} {OLD_VERSION} {OLD_SHA256} {url}")
        self.state["assets"].append(
            {"name": basename, "browser_download_url": url, "digest": f"sha256:{checksum}"}
        )
        self.state["downloads"][url] = basename
        if metadata is not None:
            self.state["metadata"][basename] = metadata
        return f"{target} {NEW_VERSION} {checksum} {url}"

    def add_arch(self):
        rows = []
        for basename in (ARCH_PACKAGE, ARCH_PACKAGE + ".sig"):
            data = basename.encode()
            (self.assets / basename).write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest()
            row = f"arch-x86_64 {ARCH_VERSION} {checksum} {ARCH_MIRROR}/{basename}"
            self.rows.append(row)
            self.state["downloads"][f"{RELEASES}/{BASE_TAG}/{basename}"] = basename
            rows.append(row)
        return rows

    def add_rpms(self, *, gui_version=NEW_VERSION):
        rows = []
        for name in RPM_NAMES:
            version = gui_version if name == "wezterm-gui" else NEW_VERSION
            rpm_version = version.replace("-", "_")
            rows.append(
                self.add_nightly(
                    "centos9-x86_64",
                    f"{name}-nightly-centos9.rpm",
                    f"{name}\t0\t{rpm_version}\t1.centos9\tx86_64",
                )
            )
        return rows

    def test_capture_writes_verified_assets_and_publisher_manifest(self):
        rows = [self.add_nightly("macos", "WezTerm-macos-nightly.zip")]
        rows.extend(self.add_arch())
        rows.append(
            self.add_nightly(
                "debian12-arm64",
                "wezterm-nightly.Debian12.arm64.deb",
                f"wezterm-nightly\t{NEW_VERSION}\tarm64",
            )
        )
        rows.extend(self.add_rpms())
        rows.append(self.windows_row)
        result = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_rows("snapshot.lock"), rows)
        self.assertFalse((self.output / "dotfiles.lock").exists())
        self.assertEqual(
            self.read_rows("SHA256SUMS"),
            [f"{row.split()[2]}  {row.rsplit('/', 1)[1]}" for row in rows],
        )
        for row in rows:
            basename = row.rsplit("/", 1)[1]
            self.assertEqual(
                (self.output / basename).read_bytes(), (self.assets / basename).read_bytes()
            )

    def read_rows(self, filename):
        return [
            line
            for line in (self.output / filename).read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]

    def test_capture_rejects_changed_download_without_exposing_output(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        self.state["assets"][0]["digest"] = f"sha256:{OLD_SHA256}"
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256", result.stderr)
        self.assertFalse(self.output.exists())
        self.assertFalse(any(path.name.startswith(".snapshot-") for path in self.root.iterdir()))

    def test_capture_uses_prefetched_metadata_without_calling_gh(self):
        row = self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        metadata = self.root / "nightly.json"
        metadata.write_text(json.dumps({"assets": self.state["assets"]}), encoding="utf-8")
        self.state["assets"] = []
        result = self.capture("--nightly-metadata", str(metadata))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_rows("snapshot.lock"), [row, self.windows_row])

    def test_capture_rejects_mixed_rpm_versions(self):
        self.add_rpms(gui_version=OLD_VERSION)
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("centos9-x86_64", result.stderr)
        self.assertFalse(self.output.exists())

    def test_capture_rejects_an_incomplete_nightly_rpm_set(self):
        self.add_rpms()
        self.state["assets"].pop()
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wezterm-mux-server-nightly-centos9.rpm", result.stderr)
        self.assertFalse(self.output.exists())

    def test_capture_verifies_the_arch_signature_file_checksum(self):
        self.add_arch()
        (self.assets / (ARCH_PACKAGE + ".sig")).write_bytes(b"unexpected signature")
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SHA-256", result.stderr)
        self.assertIn(ARCH_PACKAGE + ".sig", result.stderr)
        self.assertFalse(self.output.exists())

    def test_capture_rejects_replaced_deb_package_identity(self):
        self.add_nightly(
            "debian12-arm64",
            "wezterm-nightly.Debian12.arm64.deb",
            f"wezterm\t{NEW_VERSION}\tamd64",
        )
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wezterm-nightly.Debian12.arm64.deb", result.stderr)
        self.assertFalse(self.output.exists())

    def test_capture_preserves_existing_output_directory(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        self.output.mkdir()
        marker = self.output / "keep"
        marker.write_text("existing data", encoding="utf-8")
        result = self.capture()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("output already exists", result.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "existing data")
        self.assertEqual(list(self.output.iterdir()), [marker])

    def test_capture_seeds_windows_when_base_predates_it(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        result = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.read_rows("snapshot.lock")
        self.assertEqual(rows[-1], self.windows_row)
        self.assertTrue((self.output / "WezTerm-windows-nightly.zip").exists())
        self.assertIn(self.windows_row.split()[2], (self.output / "SHA256SUMS").read_text())

    def test_capture_updates_windows_already_in_base(self):
        url = f"{NIGHTLY}/WezTerm-windows-nightly.zip"
        self.rows.append(f"windows-x86_64 {OLD_VERSION} {OLD_SHA256} {url}")
        result = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_rows("snapshot.lock"), [self.windows_row])

    def test_capture_rejects_windows_zip_traversal_and_split_layout(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        for entries in (
            [f"WezTerm-windows-{NEW_VERSION}/wezterm.exe",
             f"WezTerm-windows-{NEW_VERSION}/wezterm-gui.exe",
             "../evil.exe"],
            [f"WezTerm-windows-{NEW_VERSION}/wezterm.exe",
             f"WezTerm-windows-{OLD_VERSION}/wezterm-gui.exe"],
            [f"WezTerm-windows-{NEW_VERSION}/wezterm.exe"],
            ["wezterm.exe", "wezterm-gui.exe"],
        ):
            with self.subTest(entries=entries):
                self.add_windows_upstream(entries)
                result = self.capture()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("WezTerm-windows-nightly.zip", result.stderr)
                self.assertFalse(self.output.exists())

    def test_lock_rewrites_only_urls(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        result = self.cli("lock", "--manifest", str(self.manifest), "--tag", TAG)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line for line in result.stdout.splitlines() if not line.startswith("#")]
        self.assertEqual(
            rows, [f"macos {OLD_VERSION} {OLD_SHA256} {RELEASES}/{TAG}/WezTerm-macos-nightly.zip"]
        )

    def test_lock_rejects_unsafe_tag(self):
        self.add_nightly("macos", "WezTerm-macos-nightly.zip")
        result = self.cli(
            "lock", "--manifest", str(self.manifest), "--tag", "snapshot-20261122/../x"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid snapshot tag", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()


class MonthlyPlanTest(unittest.TestCase):
    """Exercise the scheduled monthly policy through the actual CLI."""

    def plan(self, releases, day):
        with tempfile.TemporaryDirectory() as work:
            inventory = Path(work) / "releases.json"
            inventory.write_text(json.dumps(releases), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "plan", "--releases", str(inventory),
                 "--date", day],
                capture_output=True, text=True, check=False,
            )
        return result.returncode, json.loads(result.stdout)

    @staticmethod
    def release(tag, *, draft=False, immutable=True):
        return {"tag_name": tag, "draft": draft, "immutable": immutable,
                "published_at": None if draft else "2026-11-22T02:04:34Z"}

    def test_captures_with_latest_tag_as_base_not_latest_published(self):
        code, plan = self.plan(
            [self.release("snapshot-20261121"), self.release("snapshot-20261001-2")],
            "2026-12-23",
        )
        self.assertEqual(code, 0)
        self.assertEqual(plan, {"action": "capture", "tag": "snapshot-20261223",
                                "base_tag": "snapshot-20261121",
                                "latest_tag": "snapshot-20261121"})

    def test_revision_orders_after_bare_tag(self):
        code, plan = self.plan(
            [self.release("snapshot-20261121"), self.release("snapshot-20261121-2")],
            "2026-12-23",
        )
        self.assertEqual(plan["base_tag"], "snapshot-20261121-2")

    def test_same_month_published_snapshot_skips(self):
        code, plan = self.plan([self.release("snapshot-20261223")], "2026-12-31")
        self.assertEqual(code, 0)
        self.assertEqual(plan["action"], "skip")
        self.assertEqual(plan["existing_tag"], "snapshot-20261223")

    def test_same_month_draft_blocks(self):
        code, plan = self.plan(
            [self.release("snapshot-20261121"),
             self.release("snapshot-20261201", draft=True)],
            "2026-12-01",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")

    def test_non_immutable_or_unrelated_releases_are_not_bases(self):
        code, plan = self.plan(
            [self.release("snapshot-20261121", immutable=False),
             self.release("v1.0")],
            "2026-12-01",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")

    def test_unchanged_manifests_compare_by_row_set(self):
        with tempfile.TemporaryDirectory() as work:
            row = (f"macos {NEW_VERSION} {OLD_SHA256} "
                   f"{NIGHTLY}/WezTerm-macos-nightly.zip\n")
            base = Path(work) / "base.lock"
            candidate = Path(work) / "candidate.lock"
            base.write_text("# header\n" + row, encoding="utf-8")
            candidate.write_text(row, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "unchanged",
                 "--base-manifest", str(base),
                 "--candidate-manifest", str(candidate)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"unchanged": True})
            candidate.write_text(row.replace(NEW_VERSION, OLD_VERSION), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "unchanged",
                 "--base-manifest", str(base),
                 "--candidate-manifest", str(candidate)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(json.loads(result.stdout), {"unchanged": False})


class ManualPlanTest(unittest.TestCase):
    """Explicit dispatch tags keep maintainer control within the same policy."""

    def plan(self, releases, *extra):
        with tempfile.TemporaryDirectory() as work:
            inventory = Path(work) / "releases.json"
            inventory.write_text(json.dumps(releases), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "plan", "--releases", str(inventory),
                 "--date", "2026-12-23", *extra],
                capture_output=True, text=True, check=False,
            )
        return result.returncode, json.loads(result.stdout)

    def test_explicit_tag_same_month_as_published_still_captures(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261201")],
            "--tag", "snapshot-20261223",
        )
        self.assertEqual(code, 0)
        self.assertEqual(plan["base_tag"], "snapshot-20261201")

    def test_explicit_tag_collision_blocks(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261223", draft=True)],
            "--tag", "snapshot-20261223",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")

    def test_requested_base_must_be_published_immutable(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261121")],
            "--tag", "snapshot-20261223", "--base-tag", "snapshot-20261001",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")


class OrderingAndGuardTest(unittest.TestCase):
    """Tag ordering and dispatch guards keep published > pin monotonic."""

    def plan(self, releases, day, *extra):
        with tempfile.TemporaryDirectory() as work:
            inventory = Path(work) / "releases.json"
            inventory.write_text(json.dumps(releases), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "plan", "--releases", str(inventory),
                 "--date", day, *extra],
                capture_output=True, text=True, check=False,
            )
        return result.returncode, json.loads(result.stdout)

    def test_revision_one_is_not_a_valid_tag(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261121")],
            "2026-12-23", "--tag", "snapshot-20261223-1",
        )
        self.assertNotEqual(code, 0)

    def test_revision_orders_numerically_and_date_dominates(self):
        _, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261121-2"),
             MonthlyPlanTest.release("snapshot-20261121-10"),
             MonthlyPlanTest.release("snapshot-20261120-99")],
            "2026-12-23",
        )
        self.assertEqual(plan["base_tag"], "snapshot-20261121-10")

    def test_future_dispatch_tag_blocks(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261121")],
            "2026-12-23", "--tag", "snapshot-20271223",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")

    def test_backdated_dispatch_tag_blocks(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261223")],
            "2026-12-24", "--tag", "snapshot-20261121-2",
        )
        self.assertEqual(code, 1)
        self.assertEqual(plan["action"], "blocked")

    def test_recent_latest_snapshot_skips_monthly(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261220")], "2027-01-05",
        )
        self.assertEqual(code, 0)
        self.assertEqual(plan["action"], "skip")


class WindowsPolicyTest(unittest.TestCase):
    """A new target is a change, never a regression or an unchanged set."""

    def _module(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("snapshot", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    def test_new_windows_target_is_not_unchanged_and_not_regression(self):
        module = self._module()
        mac = module.Asset("macos", NEW_VERSION, OLD_SHA256,
                           f"{NIGHTLY}/WezTerm-macos-nightly.zip")
        win = module.Asset("windows-x86_64", NEW_VERSION, OLD_SHA256,
                           f"{NIGHTLY}/WezTerm-windows-nightly.zip")
        module.check_no_regression([mac], [mac, win])
        with tempfile.TemporaryDirectory() as work:
            base = Path(work) / "base.lock"
            candidate = Path(work) / "candidate.lock"
            base.write_text(module.render_lock([mac]), encoding="utf-8")
            candidate.write_text(module.render_lock([mac, win]), encoding="utf-8")
            self.assertFalse(module.manifests_unchanged(base, candidate))
            candidate.write_text(module.render_lock([win, mac]), encoding="utf-8")
            base.write_text(module.render_lock([mac, win]), encoding="utf-8")
            self.assertTrue(module.manifests_unchanged(base, candidate))

    def test_windows_regression_and_drop_are_refused(self):
        module = self._module()
        url = f"{NIGHTLY}/WezTerm-windows-nightly.zip"
        old = [module.Asset("windows-x86_64", NEW_VERSION, OLD_SHA256, url)]
        new = [module.Asset("windows-x86_64", OLD_VERSION, OLD_SHA256, url)]
        with self.assertRaisesRegex(ValueError, "windows-x86_64 build regressed"):
            module.check_no_regression(old, new)
        with self.assertRaisesRegex(ValueError, "drops targets"):
            module.check_no_regression(old, [])


class RegressionGateTest(unittest.TestCase):
    def test_embedded_version_regression_is_refused(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("snapshot", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        url = f"{NIGHTLY}/WezTerm-macos-nightly.zip"
        old = [module.Asset("macos", NEW_VERSION, OLD_SHA256, url)]
        new = [module.Asset("macos", OLD_VERSION, OLD_SHA256, url)]
        with self.assertRaisesRegex(ValueError, "regressed"):
            module.check_no_regression(old, new)
        module.check_no_regression(new, old)


class PublishedDefinitionTest(unittest.TestCase):
    def plan(self, releases):
        with tempfile.TemporaryDirectory() as work:
            inventory = Path(work) / "releases.json"
            inventory.write_text(json.dumps(releases), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "plan", "--releases", str(inventory),
                 "--date", "2026-12-23"],
                capture_output=True, text=True, check=False,
            )
        return result.returncode, json.loads(result.stdout)

    def test_prerelease_snapshot_blocks(self):
        release = MonthlyPlanTest.release("snapshot-20261201")
        release["prerelease"] = True
        code, plan = self.plan([release])
        self.assertEqual((code, plan["action"]), (1, "blocked"))

    def test_malformed_snapshot_tag_blocks(self):
        code, plan = self.plan([MonthlyPlanTest.release("snapshot-20261201-1")])
        self.assertEqual((code, plan["action"]), (1, "blocked"))

    def test_non_immutable_snapshot_blocks_not_ignored(self):
        code, plan = self.plan(
            [MonthlyPlanTest.release("snapshot-20261201", immutable=False),
             MonthlyPlanTest.release("snapshot-20261121")]
        )
        self.assertEqual((code, plan["action"]), (1, "blocked"))
