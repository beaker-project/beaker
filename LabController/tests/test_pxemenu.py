# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.labcontroller.pxemenu import _get_method, _get_repo_prefix

AVAILABLE = [("lab.example.com", "http://lab.example.com/os/")]


@pytest.mark.parametrize(
    "osmajor",
    [
        "RedHatEnterpriseLinux9",
        "RedHatEnterpriseLinux10",
        "CentOSStream10",
        "OracleLinux9",
        "RockyLinux9",
        "RockyLinux10",
        "AlmaLinux9",
        "AlmaLinux10",
        "Fedora45",
        "FedoraRawhide",
    ],
)
def test_inst_repo(osmajor: str) -> None:
    assert _get_repo_prefix(osmajor) == "inst."
    assert _get_method(osmajor, AVAILABLE) == ""


@pytest.mark.parametrize("osmajor", ["RedHatEnterpriseLinux8", "OracleLinux8", "RockyLinux8"])
def test_method(osmajor: str) -> None:
    assert _get_repo_prefix(osmajor) == ""
    assert _get_method(osmajor, AVAILABLE) == "method=http://lab.example.com/os/"
