# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os
import shutil
import tempfile
import unittest

from bkr.common.helpers import AtomicFileReplacement
from bkr.common.helpers_six import parse_content_type


class ParsingContentType(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(parse_content_type("type/subtype; charset=utf-8"), "type/subtype")
        self.assertEqual(parse_content_type("type/subtype"), "type/subtype")

    def test_empty(self):
        self.assertEqual(parse_content_type(""), "")


class TestAtomicFileReplacement(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def test_text_mode(self):
        dest_path = os.path.join(self.tmpdir, "textfile")
        with AtomicFileReplacement(dest_path) as f:
            f.write("hello")
        with open(dest_path) as f:
            self.assertEqual(f.read(), "hello")

    def test_binary_mode(self):
        binary_data = b"\x00\x01\xcd\xfe\xff"
        dest_path = os.path.join(self.tmpdir, "binfile")
        with AtomicFileReplacement(dest_path, binary=True) as f:
            f.write(binary_data)
        with open(dest_path, "rb") as f:
            self.assertEqual(f.read(), binary_data)
