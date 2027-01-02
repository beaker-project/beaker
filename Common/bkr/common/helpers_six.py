# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


def parse_content_type(value):
    """
    Return just content type, without options
    """
    groups = value.split(";", 1)
    return groups[0]
