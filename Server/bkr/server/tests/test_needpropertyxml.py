
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import unittest
from bkr.server import needpropertyxml

import six


decimal_prefixes = {
    'k': 10**3,
    'K': 10**3,
    'M': 10**6,
    'G': 10**9,
    'T': 10**12,
}
binary_prefixes = {
    'Ki': 2**10,
    'Mi': 2**20,
    'Gi': 2**30,
    'Ti': 2**40,
}

class BytesMultiplierTest(unittest.TestCase):

    def check_bytes_multiplier(self, units, expected):
        self.assertEqual(needpropertyxml.bytes_multiplier(units), expected)

def add_bytes_multiplier_case(units, expected):
    def case(self):
        self.check_bytes_multiplier(units, expected)
    case.__name__ = 'test_bytes_multiplier_%s' % units
    setattr(BytesMultiplierTest, case.__name__, case)

add_bytes_multiplier_case('bytes', 1)
add_bytes_multiplier_case('B', 1)
for prefix, multiplier in six.iteritems(decimal_prefixes):
    add_bytes_multiplier_case(prefix + 'B', multiplier)
for prefix, multiplier in six.iteritems(binary_prefixes):
    add_bytes_multiplier_case(prefix + 'B', multiplier)
