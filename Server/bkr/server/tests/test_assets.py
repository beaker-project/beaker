# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import unittest

from bkr.server.assets import rewrite_css_urls, wrap_templates


class RewriteCssUrlsTest(unittest.TestCase):
    def test_relative_url(self):
        self.assertEqual(
            "src: url('../font-awesome/fonts/a.eot?#iefix&v=4.7.0')",
            rewrite_css_urls("src: url('../fonts/a.eot?#iefix&v=4.7.0')", "font-awesome/css"),
        )

    def test_url_without_quotes(self):
        self.assertEqual("url(../lib/img/a.png)", rewrite_css_urls("url(img/a.png)", "lib"))

    def test_url_in_the_top_directory(self):
        self.assertEqual('url("../a.png")', rewrite_css_urls('url("a.png")', ""))

    def test_other_urls_are_kept(self):
        for css in [
            "url(data:image/png;base64,abc=)",
            'url("http://example.com/a.png")',
            "url('https://example.com/a.png')",
            "url(/a.png)",
            "url(#shape)",
        ]:
            self.assertEqual(css, rewrite_css_urls(css, "lib"))


class WrapTemplatesTest(unittest.TestCase):
    def test_template(self):
        self.assertEqual(
            "window.JST = window.JST || {};\n"
            'window.JST["dir/name"] = _.template("<p class=\\"x\\">\\u2026</p>\\n");\n',
            wrap_templates([("dir/name", '<p class="x">\u2026</p>\n')]),
        )
