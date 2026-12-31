# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy


class RhelTree(TreeStrategy):
    """RHEL and its rebuilds, with a `[variant-*]` section for each variant"""

    def matches(self, treeinfo: Tparser) -> bool:
        return super().matches(treeinfo) and treeinfo.has_section_startswith("variant-")
