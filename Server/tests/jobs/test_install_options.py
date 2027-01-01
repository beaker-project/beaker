# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.installopts import InstallOptionsText


def test_install_options_text_keeps_the_text():
    assert InstallOptionsText(kernel_options="b=2 a=1").kernel_options == "b=2 a=1"


def test_install_options_text_rejects_an_unclosed_quote():
    with pytest.raises(InvalidError, match="Error parsing ks_meta: No closing quotation"):
        InstallOptionsText(ks_meta="'")
