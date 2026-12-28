
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import cherrypy
from sqlalchemy import not_
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import joinedload
from turbogears import expose, validate, redirect, paginate
from bkr.server.widgets import TasksWidget, TaskSearchForm
from bkr.server.xmlrpccontroller import RPCRoot
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.model import (Distro, Task, OSMajor, Recipe, RecipeSet,
                              RecipeTask, DistroTree, Job, Arch, OSVersion,
                              RecipeTaskResult, System,
                              SystemResource, RecipeResource)
from bkr.server.rpc.tasks import Tasks as TasksRPC

import six


class Tasks(RPCRoot, TasksRPC):
    # For XMLRPC methods in this class.
    exposed = True

    task_form = TaskSearchForm()
    task_widget = TasksWidget()

    @expose(template='bkr.server.templates.task_search')
    @validate(form=task_form)
    @paginate('tasks',default_order='-id', limit=30)
    def executed(self, hidden={}, **kw):
        tmp = self._do_search(hidden, **kw)
        tmp['form'] = self.task_form
        tmp['action'] = './do_search'
        tmp['value'] = None
        tmp['options'] = dict()
        return tmp

    @expose(template='bkr.server.templates.tasks')
    @validate(form=task_form)
    @paginate('tasks',default_order='-id', limit=30, max_limit=None)
    def do_search(self, hidden={}, **kw):
        return self._do_search(hidden=hidden, **kw)

    def _do_search(self, hidden={}, **kw):
        tasks = RecipeTask.query.join(RecipeTask.recipe).join(Recipe.recipeset).join(RecipeSet.job) \
            .filter(not_(Job.is_deleted)) \
            .options(joinedload(RecipeTask.task),
                     joinedload(RecipeTask.results).joinedload(RecipeTaskResult.logs))

        recipe_task_id = kw.get('recipe_task_id')
        if recipe_task_id:
            if isinstance(recipe_task_id, six.string_types):
                tasks = tasks.filter(RecipeTask.id == recipe_task_id)
            elif isinstance(recipe_task_id, list):
                tasks = tasks.filter(RecipeTask.id.in_(recipe_task_id))
        if 'recipe_id' in kw: #most likely we are coming here from a LinkRemoteFunction in recipe_widgets
            tasks = tasks.filter(Recipe.id == kw['recipe_id'])
            hidden = dict(distro_tree=1, system=1)
        if kw.get('distro_tree_id'):
            tasks =  tasks.join(Recipe.distro_tree) \
                    .filter(DistroTree.id == kw.get('distro_tree_id'))
            hidden = dict(distro_tree=1)
        elif kw.get('distro_id'):
            tasks = tasks.join(Recipe.distro_tree).join(DistroTree.distro) \
                    .filter(Distro.id == kw.get('distro_id'))
        if kw.get('task_id'):
            try:
                tasks = tasks.join(RecipeTask.task).filter(Task.id==kw.get('task_id'))
                hidden = dict(task = 1,
                             )
            except InvalidRequestError:
                return "<div>Invalid data:<br>%r</br></div>" % kw
        if kw.get('system_id'):
            tasks = tasks.join(
                    Recipe.resource.of_type(SystemResource),
                    SystemResource.system)\
                    .filter(System.id == kw.get('system_id'))\
                    .order_by(RecipeTask.id.desc())
            hidden = dict(system=1)
        if kw.get('job_id'):
            job_id = kw.get('job_id')
            if not isinstance(job_id, list):
                job_id = [job_id]
            tasks = tasks.filter(Job.id.in_(job_id))
        if kw.get('system'):
            tasks = tasks.join(RecipeResource)\
                    .filter(RecipeResource.fqdn.like('%%%s%%' % kw.get('system')))
        if kw.get('task'):
            # Shouldn't have to do this.  This only happens on the LinkRemoteFunction calls
            kw['task'] = kw.get('task').replace('%2F','/')
            tasks = tasks.filter(RecipeTask.name.like('%s' % kw.get('task').replace('*','%%')))
        if kw.get('version'):
            tasks = tasks.filter(RecipeTask.version.like(kw.get('version').replace('*', '%')))
        if kw.get('distro'):
            tasks = tasks.join(Recipe.distro_tree).join(DistroTree.distro) \
                    .filter(Distro.name.like('%%%s%%' % kw.get('distro')))
        if kw.get('arch_id'):
            tasks = tasks.join(Recipe.distro_tree).join(DistroTree.arch) \
                    .filter(Arch.id == kw.get('arch_id'))
        if kw.get('status'):
            tasks = tasks.filter(RecipeTask.status == kw['status'])
        if kw.get('is_failed'):
            tasks = tasks.filter(RecipeTask.is_failed())
        elif kw.get('result'):
            tasks = tasks.filter(RecipeTask.result == kw['result'])
        if kw.get('osmajor_id'):
            tasks.join(Recipe.distro_tree).join(DistroTree.distro) \
                .join(Distro.osversion) \
                .join(OSVersion.osmajor) \
                .filter(OSMajor.id == kw.get('osmajor_id'))
        if kw.get('whiteboard'):
            tasks = tasks.filter(Recipe.whiteboard==kw.get('whiteboard'))
        return dict(tasks = tasks,
                    hidden = hidden,
                    task_widget = self.task_widget)

    @expose()
    def default(self, *args, **kw):
        if cherrypy.request.method != 'GET':
            raise cherrypy.HTTPError(404)
        try:
            task = Task.by_name("/%s" % "/".join(args))
        except DatabaseLookupError as e:
            raise cherrypy.HTTPError(status=404, message='%s' % e)
        redirect("/tasks/%s" % task.id)
