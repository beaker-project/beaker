
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from sqlalchemy.exc import InvalidRequestError
from turbogears import expose, flash, redirect

from bkr.server import identity
from bkr.server.controller_utilities import restrict_http_method
from bkr.server.model import Distro, DistroActivity
from bkr.server.rpc.distros import Distros as DistrosRPC
from bkr.server.widgets import DistroTags, TaskSearchForm
from bkr.server.xmlrpccontroller import RPCRoot

__all__ = ['Distros']

class Distros(RPCRoot, DistrosRPC):
    # For XMLRPC methods in this class.
    exposed = True

    tag_form = DistroTags(name='tags')

    @expose(template="bkr.server.templates.distro")
    def view(self, id=None, *args, **kw):
        try:
            distro = Distro.by_id(id)
        except InvalidRequestError:
            flash(u"Invalid distro id %s" % id)
            redirect(".")
        is_admin = identity.current.user and identity.current.user.is_admin() or False
        task_form = TaskSearchForm(hidden=dict(distro=True, osmajor_id=True))
        return dict(title       = 'Distro',
                    value       = distro,
                    value_task  = dict(distro_id = distro.id),
                    form        = self.tag_form,
                    form_task   = task_form,
                    action      = './save_tag',
                    action_task = '/tasks/do_search',
                    options   = dict(tags = distro.tags,
                                    readonly = not is_admin))

    @expose()
    @identity.require(identity.has_permission('tag_distro'))
    def save_tag(self, id=None, tag=None, *args, **kw):
        try:
            distro = Distro.by_id(id)
        except InvalidRequestError:
            flash(u"Invalid distro id %s" % id)
            redirect(".")
        if tag['text']:
            distro.tags.append(tag['text'])
            distro.activity.append(DistroActivity(
                    user=identity.current.user, service=u'WEBUI',
                    action=u'Added', field_name=u'Tag',
                    old_value=None, new_value=tag['text']))
        flash(u"Added Tag %s" % tag['text'])
        redirect("./view?id=%s" % id)

    @expose()
    @identity.require(identity.has_permission('tag_distro'))
    @restrict_http_method('post')
    def tag_remove(self, id=None, tag=None, *args, **kw):
        try:
            distro = Distro.by_id(id)
        except InvalidRequestError:
            flash(u"Invalid distro id %s" % id)
            redirect(".")
        if tag:
            for dtag in distro.tags:
                if dtag == tag:
                    distro.tags.remove(dtag)
                    distro.activity.append(DistroActivity(
                            user=identity.current.user, service=u'WEBUI',
                            action=u'Removed', field_name=u'Tag',
                            old_value=tag, new_value=None))
                    flash(u"Removed Tag %s" % tag)
        redirect("./view?id=%s" % id)

# for sphinx
distros = Distros
