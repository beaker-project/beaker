# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import unittest

from bkr.server.app import app
from bkr.server.search_redirects import indexed_searches
from bkr.server.util import (
    check_password_strength,
    rpm_version_key,
    url,
    validate_email_address,
)


class UrlTest(unittest.TestCase):
    def test_returns_native_str_in_request_context(self):
        with app.test_request_context("/reserve_system"):
            result = url("/get_search_options")
        self.assertIsInstance(result, str)
        self.assertNotIn("u'", str({"controller": result}))

    def test_appends_query_params(self):
        self.assertEqual(url("/jobs", job_id=1), "/jobs?job_id=1")

    def test_skips_none_params(self):
        self.assertEqual(url("/jobs", job_id=None), "/jobs")

    def test_expands_list_params(self):
        self.assertEqual(url("/jobs", id=[1, 2]), "/jobs?id=1&id=2")

    def test_appends_to_existing_query_string(self):
        self.assertEqual(url("/jobs?a=1", b=2), "/jobs?a=1&b=2")

    def test_rejects_non_dict_params(self):
        self.assertRaises(TypeError, url, "/jobs", "notadict")


class ValidateEmailAddressTest(unittest.TestCase):
    def test_strips_whitespace(self):
        self.assertEqual(validate_email_address(" User@Example.com "), "User@Example.com")

    def test_accepts_internal_domains(self):
        for address in ["user@lab.local", "user@example.invalid", "root@server.beaker"]:
            self.assertEqual(validate_email_address(address), address)

    def test_rejects_invalid_addresses(self):
        for address in ["", "user", "user@localhost", "us er@example.com", "user@@example.com"]:
            with self.assertRaises(ValueError, msg=address):
                validate_email_address(address)


class CheckPasswordStrengthTest(unittest.TestCase):
    def test_accepts_strong_passwords(self):
        for password in ["gyfrinachol", "k9#Qz!8w", "correct horse battery staple", "aB3$x" * 30]:
            check_password_strength("root password", password)

    def test_rejects_short_passwords(self):
        with self.assertRaisesRegex(ValueError, "The root password is shorter than 8 characters"):
            check_password_strength("root password", "k9#Qz!8")

    def test_rejects_passwords_which_are_easy_to_guess(self):
        for password in ["password", "P@ssw0rd", "changeme123", "abcdefgh", "aaaaaaaa", "19900101"]:
            with self.assertRaisesRegex(
                ValueError, "The root password is easy to guess", msg=password
            ):
                check_password_strength("root password", password)


class IndexedSearchesTest(unittest.TestCase):
    def test_returns_rows_in_numeric_order(self):
        args = {
            "search-10.table": "Name",
            "search-2.table": "Arch",
            "search-2.value": "x86_64",
            "othersearch-0.table": "Tag",
            "search-x.table": "Tag",
            "simplesearch": "abc",
        }
        self.assertEqual(
            indexed_searches(args, "search"),
            [{"table": "Arch", "value": "x86_64"}, {"table": "Name"}],
        )


class RpmVersionKeyTest(unittest.TestCase):
    def test_orders_versions(self):
        versions = ["1.0~rc1", "1.0", "1.0^git1", "1.0a", "1.0.1", "1.2", "1.10", "2"]
        self.assertEqual(sorted(reversed(versions), key=rpm_version_key), versions)

    def test_ignores_separators_and_leading_zeros(self):
        self.assertEqual(rpm_version_key("1.05"), rpm_version_key("1_5"))
