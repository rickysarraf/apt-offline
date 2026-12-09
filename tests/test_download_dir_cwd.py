#!/usr/bin/env python3
"""apt-offline get must not change the process's working directory.

download_from_web() used to call os.chdir(download_dir), and the callers
then passed the bare file name to writeData(), writeToCache() and
buildChangelog(). Every download thread shares one working directory, so
a relative --cache-dir was resolved against the download directory once
the first download had started, and the file was never cached.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = ("one_1.0_all.deb", "two_1.0_all.deb")


class DownloadDirCwdTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="apt-offline-cwd-")
        www = os.path.join(self.directory, "www")
        os.mkdir(www)
        self.uris = os.path.join(self.directory, "sig.uris")
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=www
        )
        handler.log_message = lambda *args: None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        with open(self.uris, "w") as handle:
            for name in PACKAGES:
                body = ("DEB-BYTES-" + name).encode()
                with open(os.path.join(www, name), "wb") as deb:
                    deb.write(body)
                handle.write("'%s/%s' %s %d SHA256:%s\n" % (
                    base, name, name, len(body), hashlib.sha256(body).hexdigest()))
        os.mkdir(os.path.join(self.directory, "downloads"))
        os.mkdir(os.path.join(self.directory, "cache"))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_relative_cache_dir_receives_every_download(self):
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "apt-offline"), "get", self.uris,
             "--download-dir", "downloads", "--cache-dir", "cache",
             "--threads", "2"],
            cwd=self.directory, capture_output=True, text=True, timeout=120,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        for name in PACKAGES:
            body = ("DEB-BYTES-" + name).encode()
            for folder in ("downloads", "cache"):
                path = os.path.join(self.directory, folder, name)
                self.assertTrue(os.path.isfile(path), "%s missing\n%s" % (path, output))
                with open(path, "rb") as handle:
                    self.assertEqual(handle.read(), body)


if __name__ == "__main__":
    unittest.main()
