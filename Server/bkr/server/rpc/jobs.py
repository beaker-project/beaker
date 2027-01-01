# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

from sqlalchemy import and_, not_
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.bexceptions import BX, BeakerException
from bkr.server import identity
from bkr.server.core.errors import ConflictError, ForbiddenError, InvalidError
from bkr.server.database import session
from bkr.server.jobs import service
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.model import (
    Job,
    TaskBase,
)
from bkr.server.rpc import expose, register
from bkr.server.util import parse_untrusted_xml

log = logging.getLogger(__name__)


@register("jobs")
class Jobs:
    # For XMLRPC methods in this class.
    exposed = True

    @expose
    def list(self, tags, days_complete_for, family, product, **kw):
        """
        Lists Jobs, filtered by the given criteria.
        :param tags: limit to recipe sets which have one of these retention tags
        :type tags: string or array of strings
        :param days_complete_for: limit to recipe sets which completed at least this many days ago
        :type days_complete_for: integer
        :param family: limit to recipe sets which used distros with this family name
        :type family: string

        Returns a two-element array. The first element is an array of JobIDs
        of the form ``'J:123'``, suitable to be passed to the
        :meth:`jobs.delete_jobs` method. The second element is a human-readable
        count of the number of Jobs matched. Does not return deleted jobs.

        .. deprecated:: 0.9.4
            Use :meth:`jobs.filter` instead.
        """

        jobs = {
            "tags": tags,
            "daysComplete": days_complete_for,
            "family": family,
            "product": product,
        }

        return self.filter(jobs)

    @expose
    def filter(self, filters):
        """
        Returns a list of details for jobs filtered by the given criteria.

        The *filter* argument must be a an XML-RPC structure (dict) specifying
        filter criteria. The following keys are recognised:

            'tags'
                List of job tags.
            'daysComplete'
                Number of days elapsed since the jobs completion.
            'family'
                Job distro family, for example ``'RedHatEnterpriseLinuxServer5'``.
            'product'
                Job product name
            'owner'
                Job owner username
            'mine'
                Inclusion is equivalent to including own username in 'owner'
            'group'
                Job group name
            'my-group'
                Jobs for any of the given user's groups.
            'whiteboard'
                Job whiteboard (substring match)
            'limit'
                Integer limit to number of jobs returned.
            'minid'
                Min JobID of the jobs to search
            'maxid'
                Maximum Job ID of the jobs to search
            'is_finished'
                If True, limit to jobs which are finished(completed, aborted, cancelled)
                If False, limit to jobs which are not finished.

        Returns an array of JobIDs of the form ``'J:123'``, suitable to be passed
        to the :meth:`jobs.delete_jobs` method. Does not return deleted jobs.
        """

        # if  min/max/both IDs have been specified, filter it right here
        minid = filters.get("minid", None)
        maxid = filters.get("maxid", None)
        jobs = session.query(Job)
        if minid:
            jobs = jobs.filter(Job.id >= minid)
        if maxid:
            jobs = jobs.filter(Job.id <= maxid)

        tags = filters.get("tags", None)
        complete_days = filters.get("daysComplete", None)
        family = filters.get("family", None)
        product = filters.get("product", None)
        owner = filters.get("owner", None)
        group = filters.pop("group", None)
        my_groups = filters.pop("my_groups", None)
        whiteboard = filters.get("whiteboard", None)
        mine = filters.get("mine", None)
        limit = filters.get("limit", None)
        is_finished = filters.get("is_finished", None)

        # identity.not_anonymous() wrongly returns True for anonymous XML-RPC
        if (mine or my_groups) and not identity.current.user:
            raise BX("You need to be authenticated to use the --mine or --my_groups filter.")

        if mine:
            if owner:
                if isinstance(owner, list):
                    owner.append(identity.current.user.user_name)
                else:
                    owner = [owner, identity.current.user.user_name]
            else:
                owner = identity.current.user.user_name

        if my_groups:
            if group:
                if isinstance(group, str):
                    group = [group]
                group.extend([g.group_name for g in identity.current.user.groups])
            else:
                group = [g.group_name for g in identity.current.user.groups]

        jobs = jobs.order_by(Job.id.desc())
        if tags:
            jobs = Job.by_tag(tags, jobs)
        if complete_days:
            jobs = jobs.filter(Job.completed_n_days_ago(int(complete_days)))
        if family:
            jobs = Job.has_family(family, jobs)
        if product:
            jobs = Job.by_product(product, jobs)
        if owner:
            jobs = Job.by_owner(owner, jobs)
        if group:
            try:
                jobs = Job.by_groups(group, jobs)
            except NoResultFound:
                raise BX("No such group %r" % group)
        if whiteboard:
            jobs = jobs.filter(Job.whiteboard.like("%%%s%%" % whiteboard))
        # is_finished is a tri-state value, True limit finished job, False limit unfinished job, None don't limit
        if is_finished:
            jobs = jobs.filter(and_(Job.is_finished(), not_(Job.is_dirty)))
        elif is_finished is False:
            jobs = jobs.filter(not_(Job.is_finished()))
        jobs = jobs.filter(not_(Job.is_deleted))

        if limit:
            limit = int(limit)
            jobs = jobs.limit(limit)

        jobs = jobs.with_entities(Job.id)

        return_value = ["J:%s" % j[0] for j in jobs]
        return return_value

    @expose
    @identity.require(identity.not_anonymous())
    def delete_jobs(
        self, jobs=None, tag=None, complete_days=None, family=None, dryrun=False, product=None
    ):
        """
        delete_jobs will mark the job to be deleted

        To select jobs by id, pass an array for the *jobs* argument. Elements
        of the array must be strings of the form ``'J:123'``.
        Alternatively, pass some combination of the *tag*, *complete_days*, or
        *family* arguments to select jobs for deletion. These arguments behave
        as per the :meth:`jobs.list` method.

        If *dryrun* is True, deletions will be reported but nothing will be
        modified.

        Admins are not be able to delete jobs which are not owned by
        themselves by using the tag, complete_days etc kwargs, instead, they
        should do that via the *jobs* argument.
        """
        deleted_jobs = []
        if jobs:  # Turn them into job objects
            if not isinstance(jobs, list):
                jobs = [jobs]
            for j_id in jobs:
                job = TaskBase.get_by_t_id(j_id)
                if not isinstance(job, Job):
                    raise BeakerException("Incorrect task type passed %s" % j_id)
                try:
                    service.delete_job(session, job.id, user=identity.current.user)
                except ForbiddenError:
                    raise BeakerException("You don't have permission to delete job %s" % j_id)
                except (InvalidError, ConflictError):
                    continue
                deleted_jobs.append(job)
        else:
            # only allow people to delete their own jobs while using these kwargs
            query = Job.find_jobs(
                tag=tag,
                complete_days=complete_days,
                family=family,
                product=product,
                owner=identity.current.user.user_name,
            )
            query = query.filter(Job.is_finished()).filter(not_(Job.is_deleted))
            for job in query:
                job.delete()
                deleted_jobs.append(job)

        msg = "Jobs deleted"
        if dryrun:
            session.rollback()
            msg = "Dryrun only. %s" % (msg)
        return "%s: %s" % (msg, [j.t_id for j in deleted_jobs])

    # XMLRPC method
    @expose
    @identity.require(identity.not_anonymous())
    def upload(self, jobxml, ignore_missing_tasks=False):
        """
        Queues a new job.

        :param jobxml: XML description of job to be queued
        :type jobxml: string
        :param ignore_missing_tasks: pass True for this parameter to cause
            unknown tasks to be silently discarded (default is False)
        :type ignore_missing_tasks: bool
        """
        if isinstance(jobxml, str):
            jobxml = jobxml.encode("utf8")
        job_request = parse_job_xml(parse_untrusted_xml(jobxml))
        job = service.submit_job(session, job_request, identity.current.user, ignore_missing_tasks)
        return "J:%s" % job.id

    @expose
    @identity.require(identity.not_anonymous())
    def stop(self, job_id, stop_type, msg=None):
        """
        Set job status to Completed
        """
        try:
            job = Job.by_id(job_id)
        except InvalidRequestError:
            raise BX("Invalid job ID: %s" % job_id)
        if not job.can_stop(identity.current.user):
            raise BX("You don't have permission to stop job %s" % job_id)
        if stop_type not in job.stop_types:
            raise BX("Invalid stop_type: %s, must be one of %s" % (stop_type, job.stop_types))
        kwargs = dict(msg=msg)
        return getattr(job, stop_type)(**kwargs)
