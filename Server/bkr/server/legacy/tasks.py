
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from sqlalchemy import not_
from sqlalchemy.orm import joinedload
from turbogears import expose, paginate

from bkr.server.model import (
    Job,
    Recipe,
    RecipeSet,
    RecipeTask,
    RecipeTaskResult,
)
from bkr.server.rpc.tasks import Tasks as TasksRPC
from bkr.server.widgets import TasksWidget
from bkr.server.xmlrpccontroller import RPCRoot


class Tasks(RPCRoot, TasksRPC):
    # For XMLRPC methods in this class.
    exposed = True

    task_widget = TasksWidget()

    @expose(template='bkr.server.templates.tasks')
    @paginate('tasks',default_order='-id', limit=30, max_limit=None)
    def do_search(self, recipe_id, is_failed=None, **kw):
        tasks = RecipeTask.query.join(RecipeTask.recipe).join(Recipe.recipeset).join(RecipeSet.job) \
            .filter(not_(Job.is_deleted), Recipe.id == recipe_id) \
            .options(joinedload(RecipeTask.task),
                     joinedload(RecipeTask.results).joinedload(RecipeTaskResult.logs))
        if is_failed:
            tasks = tasks.filter(RecipeTask.is_failed())
        return dict(tasks=tasks,
                    hidden=dict(distro_tree=1, system=1),
                    task_widget=self.task_widget)
