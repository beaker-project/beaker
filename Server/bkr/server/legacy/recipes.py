
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import cherrypy
from sqlalchemy.exc import InvalidRequestError
from turbogears import expose, flash, redirect
from bkr.server.widgets import RecipeWidget
from bkr.server import identity
from bkr.server.xmlrpccontroller import RPCRoot
from bkr.server.model import (Recipe, TaskStatus, LogRecipe, LogRecipeTask, LogRecipeTaskResult)
from bkr.server.rpc.recipes import Recipes as RecipesRPC
from bkr.server.legacy.recipetasks import RecipeTasks


class Recipes(RPCRoot, RecipesRPC):
    exposed = True

    tasks = RecipeTasks()

    recipe_widget = RecipeWidget()

    log_types = dict(R = LogRecipe,
                     T = LogRecipeTask,
                     E = LogRecipeTaskResult,
                    )

    @expose(template="bkr.server.templates.recipe-old")
    def default(self, id, *args, **kwargs):
        # When flask returns a 404, it falls back to here so we need to
        # raise a cherrypy 404.
        if cherrypy.request.method == 'POST':
            raise cherrypy.HTTPError(404)
        if args:
            raise cherrypy.HTTPError(404)
        if cherrypy.request.path.endswith('/'):
            raise cherrypy.HTTPError(404)
        try:
            recipe = Recipe.by_id(id)
        except InvalidRequestError:
            flash(u"Invalid recipe id %s" % id)
            redirect(".")
        if recipe.is_deleted:
            flash(u"Invalid %s, has been deleted" % recipe.t_id)
            redirect(".")
        if recipe.is_finished() or recipe.status == TaskStatus.reserved:
            recipe.set_reviewed_state(identity.current.user, True)
        return dict(title   = 'Recipe',
                    recipe_widget        = self.recipe_widget,
                    recipe               = recipe)
