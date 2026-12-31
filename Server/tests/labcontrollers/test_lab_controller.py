# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest


def test_lab_controller_rejects_an_empty_fqdn(lab_controller):
    with pytest.raises(ValueError, match="Lab controller FQDN must not be empty"):
        lab_controller.fqdn = ""


def test_lab_controller_rejects_an_invalid_fqdn(lab_controller):
    with pytest.raises(ValueError, match="Invalid FQDN for lab controller"):
        lab_controller.fqdn = "invalid_lc_fqdn"
