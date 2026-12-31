# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import Importer
from bkr.labcontroller.distro_import.compose import find_compose_importer
from bkr.labcontroller.distro_import.naked import NakedTree
from bkr.labcontroller.distro_import.trees.importer import find_tree_importer


def get_importer(url: str, options) -> Importer:
    """Return the importer for .composeinfo, .treeinfo or the command line options"""
    importer = find_compose_importer(url) or find_tree_importer(url)
    if importer:
        return importer
    if NakedTree.matches(options):
        logging.info("Attempting to import: %s", url)
        return NakedTree()
    raise BX("No valid importer found for %s" % url)
