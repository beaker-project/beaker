# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.common.bexceptions import BX
from bkr.common.helpers import utcnow
from bkr.server import identity
from bkr.server.database import session
from bkr.server.model import GroupMembershipType, Job, System, SystemAccessPolicyRule, SystemPool


def _disable(user, method, msg="Your account has been temporarily disabled"):
    # cancel all queued and running jobs
    Job.cancel_jobs_by_user(user, msg)


def _remove(user, method, **kw):
    if user == identity.current.user:
        raise BX("You cannot remove yourself")

    # cancel all running and queued jobs
    Job.cancel_jobs_by_user(user, "User %s removed" % user.user_name)

    # Return all systems in use by this user
    for system in System.query.filter(System.user == user):
        reservation = system.open_reservation
        system.unreserve(reservation=reservation, service=method)
    # Return all loaned systems in use by this user
    for system in System.query.filter(System.loaned == user):
        system.record_activity(
            user=identity.current.user,
            service=method,
            action="Changed",
            field="Loaned To",
            old="%s" % system.loaned,
            new=None,
        )
        system.loaned = None
    # Remove the user from all system access policies
    for rule in SystemAccessPolicyRule.query.filter_by(user=user):
        rule.record_deletion(service=method)
        session.delete(rule)
    # Change the owner to the caller
    newowner = kw.get("newowner", identity.current.user)
    for system in System.query.filter(System.owner == user):
        system.owner = newowner
        system.record_activity(
            user=identity.current.user,
            service=method,
            action="Changed",
            field="Owner",
            old="%s" % user,
            new="%s" % newowner,
        )
    for pool in SystemPool.query.filter(SystemPool.owning_user == user):
        pool.change_owner(user=newowner, service=method)
    # Remove the user from all groups
    for group in user.groups:
        if group.membership_type != GroupMembershipType.inverted:
            group.remove_member(user=user, agent=identity.current.user, service=method)
    # Finally remove the user
    user.removed = utcnow()


def _unremove(user):
    user.removed = None
    user.disabled = False
