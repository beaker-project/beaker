# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import sys
from importlib import import_module

import pytest

from bkr.common import __version__


@pytest.mark.parametrize(
    "tool",
    [
        "beakerd",
        "init",
        "ipxe_image",
        "log_delete",
        "product_update",
        "refresh_ldap",
        "repo_update",
        "sync_tasks",
        "usage_reminder",
    ],
)
def test_version_option_prints_the_version(tool, monkeypatch, capsys):
    main = import_module(f"bkr.server.tools.{tool}").main
    monkeypatch.setattr(sys, "argv", [tool, "--version"])

    with pytest.raises(SystemExit):
        main()

    assert capsys.readouterr().out == f"{__version__}\n"
