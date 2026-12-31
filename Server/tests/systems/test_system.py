# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.model import Power, ReleaseAction, System, SystemStatus


@pytest.fixture
def system():
    return System(fqdn="system.example.com")


# https://bugzilla.redhat.com/show_bug.cgi?id=1037878
def test_system_rejects_an_empty_fqdn(system):
    with pytest.raises(ValueError, match="System must have an associated FQDN"):
        system.fqdn = ""


# https://bugzilla.redhat.com/show_bug.cgi?id=1037878
def test_system_rejects_an_invalid_fqdn(system):
    with pytest.raises(ValueError, match="Invalid FQDN for system"):
        system.fqdn = "invalid_system_fqdn"


def test_system_rejects_a_status_reason_when_it_is_not_broken(lab_controller):
    system = System(
        fqdn="system.example.com",
        lab_controller=lab_controller,
        status=SystemStatus.automated,
    )

    with pytest.raises(ValueError, match="Cannot set status reason when status is Automated"):
        system.status_reason = "Currently is broken"


def test_system_is_powered_off_on_release_by_default(system):
    assert system.release_action == ReleaseAction.power_off


# https://bugzilla.redhat.com/show_bug.cgi?id=1039514
@pytest.mark.parametrize(
    "permission",
    [
        "can_borrow",
        "can_change_owner",
        "can_configure_netboot",
        "can_edit",
        "can_edit_policy",
        "can_lend",
        "can_power",
        "can_reserve",
        "can_reserve_manually",
        "can_return_loan",
        "can_unreserve",
    ],
)
def test_permission_check_without_a_user_is_an_error(system, permission):
    with pytest.raises(RuntimeError, match="unauthenticated user"):
        getattr(system, permission)(None)


def test_power_rejects_an_empty_address():
    power = Power()

    with pytest.raises(ValueError, match="Power address is required"):
        power.power_address = ""


def test_power_rejects_a_negative_quiescent_period():
    power = Power()

    with pytest.raises(ValueError, match="must be greater than or equal to zero"):
        power.power_quiescent_period = -1
