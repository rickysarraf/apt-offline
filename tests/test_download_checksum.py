#!/usr/bin/env python3
"""apt-offline get must reject a .deb whose fresh download fails its checksum.

A corrupt download used to be written into the bundle and the cache, and
then crashed the changelog step with "Invalid archive member header".
"""

import functools
import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FreshDownloadChecksumTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="apt-offline-dlsum-")
        www = os.path.join(self.directory, "www")
        os.mkdir(www)
        good = b"GOOD-DEB-BYTES"
        with open(os.path.join(www, "corrupt_1.0_all.deb"), "wb") as handle:
            handle.write(b"CORRUPT")
        with open(os.path.join(www, "intact_1.0_all.deb"), "wb") as handle:
            handle.write(good)
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=www
        )
        handler.log_message = lambda *args: None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        digest = "SHA256:" + hashlib.sha256(good).hexdigest()
        self.uris = os.path.join(self.directory, "sig.uris")
        with open(self.uris, "w") as handle:
            for name in ("corrupt_1.0_all.deb", "intact_1.0_all.deb"):
                handle.write("'%s/%s' %s %d %s\n" % (base, name, name, len(good), digest))
        self.bundle = os.path.join(self.directory, "bundle.zip")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_corrupt_download_is_kept_out_of_the_bundle(self):
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "apt-offline"), "get", self.uris,
             "--bundle", self.bundle, "--threads", "2"],
            cwd=self.directory, capture_output=True, text=True, timeout=120,
        )
        with zipfile.ZipFile(self.bundle) as bundle:
            names = bundle.namelist()
        self.assertIn("intact_1.0_all.deb", names)
        self.assertNotIn("corrupt_1.0_all.deb", names)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("checksum mismatch", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
