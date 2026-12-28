
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import cherrypy
from sqlalchemy.exc import InvalidRequestError
from turbogears import expose, flash, widgets, redirect
from bkr.server.widgets import RecipeWidget, RecipeSetWidget, PriorityWidget, \
    RetentionTagWidget, JobWhiteboard, ProductWidget, JobActionWidget, \
    BeakerDataGrid
from bkr.server.xmlrpccontroller import RPCRoot
from bkr.server import identity
from bkr.server.job_utilities import Utility
from bkr.server.rpc.jobs import Jobs as JobsRPC
from bkr.server.model import (Job, RecipeSet, RetentionTag, Product, RecipeSetActivity)


class Jobs(RPCRoot, JobsRPC):
    exposed = True
    job_action_widget = JobActionWidget()
    recipeset_widget = RecipeSetWidget()
    recipe_widget = RecipeWidget()
    priority_widget = PriorityWidget() #FIXME I have a feeling we don't need this as the RecipeSet widget declares an instance of it
    product_widget = ProductWidget()
    retention_tag_widget = RetentionTagWidget()
    job_type = { 'RS' : RecipeSet,
                 'J'  : Job
               }
    whiteboard_widget = JobWhiteboard()

    @expose('json')
    def update_recipe_set_response(self, recipe_set_id, response_id):
        rs = RecipeSet.by_id(recipe_set_id)
        response = {'1': 'ack', '2': 'nak'}[response_id]
        old_response = {False: 'ack', True: 'nak'}[rs.waived]
        if old_response != response:
            rs.waived = {'ack': False, 'nak': True}[response]
            rs.record_activity(user=identity.current.user, service=u'WEBUI',
                               field=u'Ack/Nak', action=u'Changed', old=old_response,
                               new=response)
        return {'success': 1, 'rs_id': recipe_set_id}

    @expose(format='json')
    def to_xml(self, id):
        jobxml = Job.by_id(id).to_xml().toxml()
        return dict(xml=jobxml)

    @identity.require(identity.not_anonymous())
    @expose(format='json')
    def update(self, id, **kw):
        # XXX Thus function is awkward and needs to be cleaned up.
        try:
            job = Job.by_id(id)
        except InvalidRequestError:
            raise cherrypy.HTTPError(status=400, message='Invalid job id %s' % id)
        if not job.can_change_product(identity.current.user) or not \
            job.can_change_retention_tag(identity.current.user):
            raise cherrypy.HTTPError(status=403,
                    message="You don't have permission to update job id %s" % id)
        returns = {'success' : True, 'vars':{}}
        if 'retentiontag' in kw and 'product' in kw:
            retention_tag = RetentionTag.by_id(kw['retentiontag'])
            if int(kw['product']) == ProductWidget.product_deselected:
                product = None
            else:
                product = Product.by_id(kw['product'])
            old_tag = job.retention_tag if job.retention_tag else None
            returns.update(Utility.update_retention_tag_and_product(job,
                           retention_tag, product))
            job.record_activity(user=identity.current.user, service=u'WEBUI',
                                field=u'Retention Tag', action='Changed',
                                old=old_tag.tag, new=retention_tag.tag)
        elif 'retentiontag' in kw:
            retention_tag = RetentionTag.by_id(kw['retentiontag'])
            old_tag = job.retention_tag if job.retention_tag else None
            returns.update(Utility.update_retention_tag(job, retention_tag))
            job.record_activity(user=identity.current.user, service=u'WEBUI',
                                field=u'Retention Tag', action='Changed',
                                old=old_tag.tag, new=retention_tag.tag)
        elif 'product' in kw:
            if int(kw['product']) == ProductWidget.product_deselected:
                product = None
            else:
                product = Product.by_id(kw['product'])
            returns.update(Utility.update_product(job, product))
        if 'whiteboard' in kw:
            job.whiteboard = kw['whiteboard']
        return returns

    @expose(template="bkr.server.templates.job-old")
    def default(self, id):
        if cherrypy.request.path.endswith('/'):
            raise cherrypy.HTTPError(404)
        if cherrypy.request.method not in ['GET', 'HEAD']:
            raise cherrypy.HTTPError(404)

        try:
            job = Job.by_id(id)
        except InvalidRequestError:
            flash(u"Invalid job id %s" % id)
            redirect(".")

        if job.is_deleted:
            flash(u'Invalid %s, has been deleted' % job.t_id)
            redirect(".")

        recipe_set_history = [RecipeSetActivity.query.with_parent(elem,"activity") for elem in job.recipesets]
        recipe_set_data = []
        for query in recipe_set_history:
            for d in query:
                recipe_set_data.append(d)

        recipe_set_data += job.activity
        recipe_set_data = sorted(recipe_set_data, key=lambda x: x.created, reverse=True)

        job_history_grid = BeakerDataGrid(name='job_history_datagrid', fields= [
                               BeakerDataGrid.Column(name='user', getter= lambda x: x.user, title='User', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='service', getter= lambda x: x.service, title='Via', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='created', title='Created', getter=lambda x: x.created, options = dict(sortable=True)),
                               BeakerDataGrid.Column(name='object_name', getter=lambda x: x.object_name(), title='Object', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='field_name', getter=lambda x: x.field_name, title='Field Name', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='action', getter=lambda x: x.action, title='Action', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='old_value', getter=lambda x: x.old_value, title='Old value', options=dict(sortable=True)),
                               BeakerDataGrid.Column(name='new_value', getter=lambda x: x.new_value, title='New value', options=dict(sortable=True)),])

        return_dict = dict(title = 'Job',
                           recipeset_widget = self.recipeset_widget,
                           recipe_widget = self.recipe_widget,
                           hidden_id = widgets.HiddenField(name='job_id',value=job.id),
                           job_history = recipe_set_data,
                           job_history_grid = job_history_grid,
                           whiteboard_widget = self.whiteboard_widget,
                           action_widget = self.job_action_widget,
                           job = job,
                           product_widget = self.product_widget,
                           retention_tag_widget = self.retention_tag_widget,
                          )
        return return_dict
