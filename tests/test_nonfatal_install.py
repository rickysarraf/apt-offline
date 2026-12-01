#!/usr/bin/env python3
"""Unit tests for install's non-fatal errors.

install skips a file it cannot sync and goes on with the rest. Each
skip is printed as "(non-fatal)" when it happens and listed again when
install finishes, and install itself still succeeds. A skipped file is
not reported as "synced.".
"""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apt_offline_core import AptOfflineCoreLib as core

PREFIX = "ex.org_debian_dists_sid"

SIG = b"""-----BEGIN PGP SIGNATURE-----

iQIzBAABCAAdFiEEtest
=abcd
-----END PGP SIGNATURE-----
"""

PACKAGES = b"Package: foo\nVersion: 1.0\nArchitecture: amd64\n"
# Not text, not compressed, not a deb, so install has no rule for it.
BINARY = bytes(range(256)) * 4


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class RecordingLog:
    def __init__(self):
        self.lines = []

    def _rec(kind):
        def f(self, msg):
            self.lines.append((kind, msg))
        return f

    msg = _rec("msg")
    err = _rec("err")
    warn = _rec("warn")
    success = _rec("success")
    verbose = _rec("verbose")

    def text(self, kind):
        return "".join(m for k, m in self.lines if k == kind)


class NonFatalInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.payload = os.path.join(self.tmp, "payload")
        self.scratch = os.path.join(self.tmp, "scratch")
        os.mkdir(self.payload)
        os.mkdir(self.scratch)
        self.addCleanup(shutil.rmtree, self.tmp)

        release = (
            "Date: Tue, 01 Dec 2026 00:00:00 UTC\n"
            "Origin: test\n"
            "SHA256:\n"
            " %s %d main/binary-amd64/Packages\n"
            " %s %d main/binary-amd64/Sources\n"
            " %s %d main/i18n/Index\n"
            % (
                sha256(PACKAGES), len(PACKAGES),
                "0" * 64, 10,
                sha256(BINARY), len(BINARY),
            )
        ).encode()
        self.write(PREFIX + "_Release", release)
        self.write(PREFIX + "_Release.gpg", SIG)
        self.write(PREFIX + "_main_binary-amd64_Packages", PACKAGES)
        self.write(PREFIX + "_main_binary-amd64_Sources", b"Package: bar\n")
        self.write(PREFIX + "_main_i18n_Index", BINARY)

    def write(self, name, data):
        with open(os.path.join(self.payload, name), "wb") as f:
            f.write(data)

    def args(self):
        return argparse.Namespace(
            install=self.payload,
            install_simulate=True,
            skip_bug_reports=True,
            allow_unauthenticated=False,
            install_src_path=None,
            skip_changelog=True,
            strict_deb_check=False,
            extra_keyring=None,
        )

    def run_install(self):
        log = RecordingLog()
        with mock.patch.object(core, "log", log), \
                mock.patch("tempfile.gettempdir", return_value=self.scratch), \
                mock.patch.object(core, "apt_lists_lock",
                                  os.path.join(self.scratch, "lists.lock")), \
                mock.patch.object(core, "apt_packages_lock",
                                  os.path.join(self.scratch, "pkgs.lock")), \
                mock.patch.object(core.APTVerifySigs, "VerifySig",
                                  return_value=True), \
                mock.patch.object(core.APTVerifySigs, "VerifyFile",
                                  return_value=True):
            core.installer(self.args())
        final = [d for d in os.listdir(self.scratch)
                 if d.startswith("apt-update-final-path-")]
        self.assertEqual(len(final), 1)
        return log, set(os.listdir(os.path.join(self.scratch, final[0])))

    def test_skipped_files_are_non_fatal_and_summarised(self):
        log, synced = self.run_install()

        # The good files were synced, the bad ones were not.
        self.assertIn(PREFIX + "_Release", synced)
        self.assertIn(PREFIX + "_main_binary-amd64_Packages", synced)
        self.assertNotIn(PREFIX + "_main_binary-amd64_Sources", synced)
        self.assertNotIn(PREFIX + "_main_i18n_Index", synced)

        errors = [m for k, m in log.lines if k == "err"]
        # Each skip is marked non-fatal where it happens.
        marked = [m for m in errors if m.startswith("(non-fatal) ")]
        self.assertEqual(len(marked), 2, errors)
        self.assertTrue(any("_main_binary-amd64_Sources does not match its "
                            "checksum" in m for m in marked), marked)
        self.assertTrue(any("I couldn't understand file " + PREFIX
                            + "_main_i18n_Index of type" in m
                            for m in marked), marked)

        # And listed again at the end, after everything else.
        at = errors.index("2 non-fatal error(s) during install:\n")
        self.assertEqual(
            errors[at + 1:],
            ["  " + m[len("(non-fatal) "):] for m in marked],
        )
        self.assertEqual(log.lines[-3:], [("err", m) for m in errors[at:]])

    def test_synced_is_printed_only_for_synced_files(self):
        log, _ = self.run_install()
        success = log.text("success")
        self.assertIn(PREFIX + "_main_binary-amd64_Packages synced.", success)
        self.assertIn(PREFIX + "_Release synced.", success)
        self.assertNotIn("_main_i18n_Index synced.", success)
        self.assertNotIn("_main_binary-amd64_Sources synced.", success)

    def test_file_listed_twice_is_synced_once(self):
        # Debian's InRelease lists each file under SHA256: and SHA512:, so
        # Packages matches three checksum entries here, counting Release.
        self.write(PREFIX + "_InRelease", (
            "Origin: test\n"
            "SHA256:\n"
            " %s %d main/binary-amd64/Packages\n"
            "SHA512:\n"
            " %s %d main/binary-amd64/Packages\n"
            % (sha256(PACKAGES), len(PACKAGES),
               hashlib.sha512(PACKAGES).hexdigest(), len(PACKAGES))
        ).encode())
        log, synced = self.run_install()
        self.assertIn(PREFIX + "_main_binary-amd64_Packages", synced)
        self.assertEqual(log.text("success").count(
            PREFIX + "_main_binary-amd64_Packages synced."), 1)

    def test_clean_install_prints_no_summary(self):
        os.unlink(os.path.join(self.payload,
                               PREFIX + "_main_binary-amd64_Sources"))
        os.unlink(os.path.join(self.payload, PREFIX + "_main_i18n_Index"))
        log, _ = self.run_install()
        self.assertNotIn("non-fatal", log.text("err"))


class SummaryOnExitTest(unittest.TestCase):
    """install leaves through sys.exit on several paths; the summary
    must still print, and the exit status must not change."""

    def test_summary_prints_on_sys_exit_and_list_resets(self):
        def fake(args):
            core.nonFatalError("Failed to sync file x\n")
            sys.exit(0)

        log = RecordingLog()
        with mock.patch.object(core, "log", log), \
                mock.patch.object(core, "_installer", side_effect=fake):
            with self.assertRaises(SystemExit) as cm:
                core.installer(None)
            self.assertEqual(cm.exception.code, 0)
            self.assertEqual(
                [m for k, m in log.lines if k == "err"],
                ["(non-fatal) Failed to sync file x\n",
                 "1 non-fatal error(s) during install:\n",
                 "  Failed to sync file x\n"],
            )

        log = RecordingLog()
        with mock.patch.object(core, "log", log), \
                mock.patch.object(core, "_installer"):
            core.installer(None)
        self.assertEqual(log.lines, [])


if __name__ == "__main__":
    unittest.main()
