# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.compose import ComposeInfo, ComposeInfoLegacy
from bkr.labcontroller.distro_import.naked import NakedTree
from bkr.labcontroller.distro_import.trees.fedora import TreeInfoFedora, TreeInfoFedoraArm
from bkr.labcontroller.distro_import.trees.legacy import TreeInfoLegacy
from bkr.labcontroller.distro_import.trees.rhel import TreeInfoRhel, TreeInfoRhelArm
from bkr.labcontroller.distro_import.trees.rhel5 import TreeInfoRhel5
from bkr.labcontroller.distro_import.trees.rhel6 import TreeInfoRhel6
from bkr.labcontroller.distro_import.trees.rhel7 import TreeInfoRhel7
from bkr.labcontroller.distro_import.trees.rhvh import TreeInfoRHVH4

# NakedTree has to be the last one
IMPORTERS = [
    ComposeInfoLegacy,
    ComposeInfo,
    TreeInfoLegacy,
    TreeInfoRhel5,
    TreeInfoFedora,
    TreeInfoFedoraArm,
    TreeInfoRhel6,
    TreeInfoRHVH4,
    TreeInfoRhel7,
    TreeInfoRhel,
    TreeInfoRhelArm,
    NakedTree,
]


def Build(url, options=None):
    for cls in IMPORTERS:
        parser = cls.is_importer_for(url, options)
        if parser != False:
            logging.debug("\tImporter %s Matches", cls.__name__)
            logging.info("Attempting to import: %s", url)
            return cls(parser)
        logging.debug("\tImporter %s does not match", cls.__name__)
    raise BX("No valid importer found for %s" % url)
