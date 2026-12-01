#!/usr/bin/env python3
"""Unit tests for install's per-repository Signed-By keyrings (#13).

apt checks each repository against only the keyring(s) its Signed-By
names. install now does the same: it asks this machine's apt which
payload InRelease belongs to which source, then verifies with that
source's keyring. The parsing tests use fixed apt output. The gpgv
test makes two throwaway keys and is skipped without gpg and gpgv.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apt_offline_core import AptOfflineCoreLib as core

PRINT_URIS = """\
'https://pkgs.tailscale.com/stable/debian/dists/sid/InRelease' pkgs.tailscale.com_stable_debian_dists_sid_InRelease 0
'https://pkgs.tailscale.com/stable/debian/dists/sid/main/binary-amd64/Packages.xz' pkgs.tailscale.com_stable_debian_dists_sid_main_binary-amd64_Packages 0
'https://rickysarraf.github.io/debian-cosmic/dists/unstable/InRelease' rickysarraf.github.io_debian-cosmic_dists_unstable_InRelease 0
'http://deb.debian.org/debian/dists/sid/InRelease' deb.debian.org_debian_dists_sid_InRelease 0
'http://deb.debian.org/debian/dists/sid/main/i18n/Translation-en_IN.xz' deb.debian.org_debian_dists_sid_main_i18n_Translation-en%5fIN 0
'https://fp.example.org/debian/dists/stable/InRelease' fp.example.org_debian_dists_stable_InRelease 0
'https://emb.example.org/debian/dists/stable/InRelease' emb.example.org_debian_dists_stable_InRelease 0
'https://two.example.org/debian/dists/stable/InRelease' two.example.org_debian_dists_stable_InRelease 0
"""

INDEX_TARGETS = """\
MetaKey: main/binary-amd64/Packages
Base-URI: https://pkgs.tailscale.com/stable/debian/dists/sid/
Signed-By: /usr/share/keyrings/tailscale-archive-keyring.gpg
Sourcesentry: /etc/apt/sources.list.d/tailscale.list:2

MetaKey: main/i18n/Translation-en
Base-URI: https://pkgs.tailscale.com/stable/debian/dists/sid/
Signed-By: /usr/share/keyrings/tailscale-archive-keyring.gpg

MetaKey: main/binary-amd64/Packages
Base-URI: https://rickysarraf.github.io/debian-cosmic/dists/unstable/
Signed-By: /etc/apt/keyrings/debian-cosmic.gpg

MetaKey: main/binary-amd64/Packages
Base-URI: http://deb.debian.org/debian/dists/sid/
Trusted: yes

MetaKey: main/binary-amd64/Packages
Base-URI: https://fp.example.org/debian/dists/stable/
Signed-By: 0123456789ABCDEF0123456789ABCDEF01234567

MetaKey: main/binary-amd64/Packages
Base-URI: https://emb.example.org/debian/dists/stable/
Signed-By: -----BEGIN PGP PUBLIC KEY BLOCK-----
 .
 mDMEZabc
 -----END PGP PUBLIC KEY BLOCK-----
Trusted: yes

MetaKey: main/binary-amd64/Packages
Base-URI: https://two.example.org/debian/dists/stable/
Signed-By: /usr/share/keyrings/a.gpg, /usr/share/keyrings/b.gpg

MetaKey: main/binary-amd64/Packages
Base-URI: https://notfetched.example.org/dists/x/
Signed-By: /usr/share/keyrings/x.gpg
"""


class SignedByMapTests(unittest.TestCase):
    def setUp(self):
        self.m = core.buildSignedByMap(PRINT_URIS, INDEX_TARGETS)

    def test_exact_join_on_apt_file_names(self):
        self.assertEqual(
            self.m["pkgs.tailscale.com_stable_debian_dists_sid_InRelease"],
            "/usr/share/keyrings/tailscale-archive-keyring.gpg",
        )
        self.assertEqual(
            self.m["rickysarraf.github.io_debian-cosmic_dists_unstable_InRelease"],
            "/etc/apt/keyrings/debian-cosmic.gpg",
        )
        self.assertEqual(self.m["deb.debian.org_debian_dists_sid_InRelease"], "")
        # A source apt would not fetch has no payload name to match.
        self.assertNotIn("notfetched.example.org_dists_x_InRelease", self.m)
        self.assertEqual(len(self.m), 6)

    def test_signed_by_values(self):
        self.assertEqual(
            core.signedByKeyrings(
                self.m["two.example.org_debian_dists_stable_InRelease"]),
            ["/usr/share/keyrings/a.gpg", "/usr/share/keyrings/b.gpg"],
        )
        for name in ("deb.debian.org_debian_dists_sid_InRelease",
                     "fp.example.org_debian_dists_stable_InRelease",
                     "emb.example.org_debian_dists_stable_InRelease"):
            self.assertIsNone(core.signedByKeyrings(self.m[name]), name)

    def test_conflicting_targets_are_not_bound(self):
        text = INDEX_TARGETS + (
            "\nMetaKey: main/source/Sources\n"
            "Base-URI: https://pkgs.tailscale.com/stable/debian/dists/sid/\n"
            "Signed-By: /other.gpg\n"
        )
        m = core.buildSignedByMap(PRINT_URIS, text)
        self.assertIsNone(
            m["pkgs.tailscale.com_stable_debian_dists_sid_InRelease"])
        self.assertIsNone(core.payloadKeyrings(
            m, "/x/pkgs.tailscale.com_stable_debian_dists_sid_InRelease"))

    def test_one_file_name_two_signed_by_is_not_bound(self):
        # apt's file name drops the scheme and user:pass@, so these
        # three sources share one lists file.
        uris = (
            "'http://deb.example.org/debian/dists/sid/InRelease' "
            "deb.example.org_debian_dists_sid_InRelease 0\n"
            "'https://deb.example.org/debian/dists/sid/InRelease' "
            "deb.example.org_debian_dists_sid_InRelease 0\n"
            "'https://u:p@deb.example.org/debian/dists/sid/InRelease' "
            "deb.example.org_debian_dists_sid_InRelease 0\n"
        )
        name = "deb.example.org_debian_dists_sid_InRelease"

        def targets(a, b, c):
            return (
                "Base-URI: http://deb.example.org/debian/dists/sid/\n"
                "Signed-By: %s\n\n"
                "Base-URI: https://deb.example.org/debian/dists/sid/\n"
                "Signed-By: %s\n\n"
                "Base-URI: https://u:p@deb.example.org/debian/dists/sid/\n"
                "Signed-By: %s\n" % (a, b, c)
            )

        # Disagreeing in any order is a conflict.
        for order in (("/a.gpg", "/b.gpg", "/a.gpg"),
                      ("/a.gpg", "/a.gpg", "/b.gpg"),
                      ("/b.gpg", "/a.gpg", "/a.gpg")):
            m = core.buildSignedByMap(uris, targets(*order))
            self.assertIsNone(m[name], order)
            self.assertIsNone(core.payloadKeyrings(m, "/x/" + name), order)
        # Agreeing sources keep their keyring.
        m = core.buildSignedByMap(uris, targets("/a.gpg", "/a.gpg", "/a.gpg"))
        self.assertEqual(core.payloadKeyrings(m, "/x/" + name), ["/a.gpg"])

    def test_payload_names(self):
        ts = ["/usr/share/keyrings/tailscale-archive-keyring.gpg"]
        for name in ("pkgs.tailscale.com_stable_debian_dists_sid_InRelease",
                     "pkgs.tailscale.com_stable_debian_dists_sid_Release.gpg"):
            self.assertEqual(
                core.payloadKeyrings(self.m, "/tmp/p/" + name), ts, name)
        self.assertIsNone(core.payloadKeyrings(
            self.m, "/tmp/p/deb.debian.org_debian_dists_sid_InRelease"))
        self.assertIsNone(core.payloadKeyrings(
            self.m, "/tmp/p/elsewhere.example.org_dists_sid_InRelease"))
        self.assertIsNone(core.payloadKeyrings(
            None, "/tmp/p/pkgs.tailscale.com_stable_debian_dists_sid_InRelease"))


class AptQueryTests(unittest.TestCase):
    """aptSignedByMap against a stand-in apt-get on PATH."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _fakeApt(self, script):
        path = os.path.join(self.tmp, "apt-get")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + script)
        os.chmod(path, 0o755)
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"])
        return mock.patch.dict(os.environ, env)

    def test_non_utf8_output_does_not_crash(self):
        script = (
            'case "$*" in\n'
            '*print-uris*) printf "%s\\n" '
            '"\'https://r.example.org/d/InRelease\' r.example.org_d_InRelease 0";;\n'
            '*) printf "Base-URI: https://r.example.org/d/\\n'
            'Signed-By: /k.gpg\\nDescription: caf\\351\\n";;\n'
            'esac\n'
        )
        with self._fakeApt(script):
            m = core.aptSignedByMap()
        self.assertEqual(m, {"r.example.org_d_InRelease": "/k.gpg"})

    def test_failure_warns_with_apt_stderr(self):
        with self._fakeApt('echo "E: boom from apt" >&2\nexit 100\n'), \
                mock.patch.object(core.log, "warn") as warn:
            self.assertIsNone(core.aptSignedByMap())
        self.assertIn("E: boom from apt", warn.call_args[0][0])


@unittest.skipUnless(
    shutil.which("gpg") and os.access("/usr/bin/gpgv", os.X_OK),
    "needs gpg and /usr/bin/gpgv")
class GpgvBindingTests(unittest.TestCase):
    """A repository's InRelease verifies only with its own keyring."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        home = os.path.join(self.tmp, "gnupg")
        os.mkdir(home, 0o700)
        self.env = dict(os.environ, GNUPGHOME=home)
        self.rings = {}
        for who in ("a", "b"):
            uid = "Repo %s <%s@example.invalid>" % (who, who)
            self._gpg("--quick-gen-key", uid, "ed25519", "sign", "never")
            ring = os.path.join(self.tmp, who + ".gpg")
            self._gpg("--output", ring, "--export", uid)
            self.rings[who] = ring
        self.inrelease = os.path.join(self.tmp, "a_dists_sid_InRelease")
        src = os.path.join(self.tmp, "Release")
        with open(src, "w") as f:
            f.write("Origin: a\nSuite: sid\n")
        self._gpg("--local-user", "a@example.invalid", "--output",
                  self.inrelease, "--clearsign", src)

    def tearDown(self):
        subprocess.run(["gpgconf", "--kill", "gpg-agent"], env=self.env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _gpg(self, *args):
        subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "",
                        "--pinentry-mode", "loopback"] + list(args),
                       env=self.env, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_own_keyring_only(self):
        v = core.APTVerifySigs()
        self.assertTrue(v.VerifyFile(self.inrelease, [self.rings["a"]]))
        self.assertFalse(v.VerifyFile(self.inrelease, [self.rings["b"]]))

    def test_global_set_is_not_added_to_signed_by(self):
        # Put A in the global set. Signed-By B must still reject.
        v = core.APTVerifySigs()
        v.opts.extend(["--keyring", self.rings["a"]])
        self.assertTrue(v.VerifyFile(self.inrelease))
        self.assertFalse(v.VerifyFile(self.inrelease, [self.rings["b"]]))
        self.assertEqual(
            v._optsFor([self.rings["b"]]),
            ["--ignore-time-conflict", "--keyring", self.rings["b"]])

    def test_unloadable_signed_by_fails_closed(self):
        # gpgv with no --keyring reads trustedkeys.kbx in GNUPGHOME.
        # Put A there: an unloadable Signed-By must still reject.
        self._gpg("--no-default-keyring", "--keyring",
                  os.path.join(self.env["GNUPGHOME"], "trustedkeys.kbx"),
                  "--import", self.rings["a"])
        bad = os.path.join(self.tmp, "missing.asc")
        with mock.patch.dict(os.environ,
                             {"GNUPGHOME": self.env["GNUPGHOME"]}):
            v = core.APTVerifySigs()
            self.assertFalse(v.VerifyFile(self.inrelease, [bad]))
            self.assertFalse(v.VerifySig(self.inrelease, self.inrelease,
                                         [bad]))
            self.assertIsNone(v._optsFor([bad]))

    def test_global_set_without_signed_by(self):
        # The #13 failure: the key is not in trusted.gpg.d.
        self.assertFalse(core.APTVerifySigs().VerifyFile(self.inrelease))

    def test_extra_keyring_still_applies(self):
        v = core.APTVerifySigs(keyring=[self.rings["a"]])
        self.assertTrue(v.VerifyFile(self.inrelease))
        self.assertTrue(v.VerifyFile(self.inrelease, [self.rings["b"]]))


if __name__ == "__main__":
    unittest.main()
