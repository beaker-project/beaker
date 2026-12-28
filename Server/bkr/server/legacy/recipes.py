
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import cherrypy
from sqlalchemy.exc import InvalidRequestError
from turbogears import expose, flash, widgets, redirect
from bkr.server.widgets import RecipeWidget
from bkr.server import identity
from bkr.server.xmlrpccontroller import RPCRoot
from bkr.server.bexceptions import BX
from bkr.server.model import (Recipe, TaskStatus, LogRecipe, LogRecipeTask, LogRecipeTaskResult)
from bkr.server.rpc.recipes import Recipes as RecipesRPC
from bkr.server.legacy.recipetasks import RecipeTasks


class Recipes(RPCRoot, RecipesRPC):
    exposed = True

    hidden_id = widgets.HiddenField(name='id')
    confirm = widgets.Label(name='confirm', default="Are you sure you want to release the system?")
    return_reservation_form = widgets.TableForm(
        'end_recipe_reservation',
        fields = [hidden_id, confirm],
        action = './really_return_reservation',
        submit_text = u'Yes'
    )

    tasks = RecipeTasks()

    recipe_widget = RecipeWidget()

    log_types = dict(R = LogRecipe,
                     T = LogRecipeTask,
                     E = LogRecipeTaskResult,
                    )

    @identity.require(identity.not_anonymous())
    @expose()
    def really_return_reservation(self, id, msg=None):
        try:
            recipe = Recipe.by_id(id)
        except InvalidRequestError:
            raise BX("Invalid Recipe ID %s" % id)
        recipe.return_reservation()

        flash(u"Successfully released reserved system for %s" % recipe.t_id)
        redirect('/jobs/mine')

    @expose(template="bkr.server.templates.form")
    @identity.require(identity.not_anonymous())
    def return_reservation(self, recipe_id=None):
        """
        End recipe reservation
        """
        if not recipe_id:
            raise BX("No recipe id provided!")

        return dict(
            title = 'Release reserved system for Recipe %s' % recipe_id,
            form = self.return_reservation_form,
            action = './really_return_reservation',
            options = {},
            value = dict(id=recipe_id),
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
