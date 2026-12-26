#!/usr/bin/env python3
"""Unit tests for the file names install gives to uncompressed lists.

install uncompresses a downloaded .gz, .bz2 or .xz list and syncs it
under the name without the compression suffix. The name must keep every
character that is not part of the suffix: Translation-ca.gz is synced as
Translation-ca, not Translation-c.
"""

import bz2
import gzip
import lzma
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_nonfatal_install import NonFatalInstallTest, PREFIX, sha256

CONTENT = b"Description-en: a package\n"


class UncompressNamesTest(unittest.TestCase):
    setUp = NonFatalInstallTest.setUp
    write = NonFatalInstallTest.write
    args = NonFatalInstallTest.args
    run_install = NonFatalInstallTest.run_install

    def add_compressed(self, name, compress):
        data = compress(CONTENT)
        self.write(PREFIX + "_main_i18n_" + name, data)
        return data

    def add_release(self, entries):
        lines = "".join(" %s %d main/i18n/%s\n" % (sha256(d), len(d), n)
                        for n, d in entries)
        self.write(PREFIX + "_Release",
                   ("Origin: test\nSHA256:\n" + lines).encode())

    def synced(self, entries):
        self.add_release(entries)
        for n in ("main_binary-amd64_Packages", "main_binary-amd64_Sources",
                  "main_i18n_Index"):
            os.unlink(os.path.join(self.payload, PREFIX + "_" + n))
        _, synced = self.run_install()
        return synced

    def test_gzip_keeps_trailing_characters_of_the_name(self):
        # a, c, g, r, t and z are all in the set of characters of ".tar.gz".
        names = ["Translation-ca.gz", "Translation-ar.gz",
                 "Translation-ta.gz", "Translation-en.gz"]
        entries = [(n, self.add_compressed(n, gzip.compress))
                   for n in names]
        synced = self.synced(entries)
        for n in names:
            self.assertIn(PREFIX + "_main_i18n_" + n[:-len(".gz")], synced)

    def test_bzip2_keeps_trailing_characters_of_the_name(self):
        # b, z and 2 are in the set of characters of ".bz2" (nb is Norwegian).
        names = ["Translation-nb.bz2", "Translation-en.bz2"]
        entries = [(n, self.add_compressed(n, bz2.compress)) for n in names]
        synced = self.synced(entries)
        for n in names:
            self.assertIn(PREFIX + "_main_i18n_" + n[:-len(".bz2")], synced)

    def test_xz_keeps_trailing_characters_of_the_name(self):
        # x is in the set of characters of ".xz".
        names = ["Index.xz", "Translation-en.xz"]
        entries = [(n, self.add_compressed(n, lzma.compress)) for n in names]
        synced = self.synced(entries)
        for n in names:
            self.assertIn(PREFIX + "_main_i18n_" + n[:-len(".xz")], synced)


if __name__ == "__main__":
    unittest.main()
