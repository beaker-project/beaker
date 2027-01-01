# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import EmailAddress


def test_email_address_has_no_surrounding_whitespace():
    assert EmailAddress(" one@example.com ") == EmailAddress("one@example.com")


def test_email_address_rejects_an_invalid_address():
    with pytest.raises(InvalidError, match="Invalid email address 'bork'"):
        EmailAddress("bork")
