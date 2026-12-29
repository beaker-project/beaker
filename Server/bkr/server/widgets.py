
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from turbogears.widgets import (JSLink,
                                Widget, CompoundWidget, CSSLink)

from bkr.server.model import TaskStatus
from bkr.server.assets import get_assets_env
from bkr.server.helpers import make_link
from bkr.server.util import url
import logging


log = logging.getLogger(__name__)

class LocalJSLink(JSLink):
    """
    Link to local Javascript files
    """
    order = 10
    def update_params(self, d): 
        super(LocalJSLink, self).update_params(d)
        d["link"] = url(self.name)


class LocalCSSLink(CSSLink):
    """
    Link to local CSS files
    """
    def update_params(self, d):
        super(LocalCSSLink, self).update_params(d)
        d["link"] = self.name


class LocalJSBundleLink(LocalJSLink):

    template = """
        <script xmlns:py="http://purl.org/kid/ns#"
            py:for="url in urls"
            type="text/javascript" src="$url" />
        """

    def __init__(self, name, **kwargs):
        super(LocalJSBundleLink, self).__init__('bkr.server', name, **kwargs)

    def update_params(self, d):
        super(LocalJSBundleLink, self).update_params(d)
        bundle = get_assets_env()[self.name]
        d['urls'] = [url(u) for u in bundle.urls()]


class LocalCSSBundleLink(LocalCSSLink):

    template = """
        <link xmlns:py="http://purl.org/kid/ns#"
            py:for="url in urls"
            rel="stylesheet" type="text/css" media="$media"
            href="$url" />
        """

    def __init__(self, name, **kwargs):
        super(LocalCSSBundleLink, self).__init__('bkr.server', name, **kwargs)

    def update_params(self, d):
        super(LocalCSSBundleLink, self).update_params(d)
        bundle = get_assets_env()[self.name]
        d['urls'] = [url(u) for u in bundle.urls()]


jquery = LocalJSLink('bkr', '/static/javascript/jquery-2.0.2.min.js',
        order=1) # needs to come after MochiKit
beaker_js = LocalJSBundleLink('js', order=5)
beaker_css = LocalCSSBundleLink('css')


class SystemDetails(Widget):
    template = "bkr.server.templates.system_details"
    params = ['system']

class RecipeWidget(CompoundWidget):
    css = []
    template = "bkr.server.templates.recipe_widget"
    params = ['recipe', 'recipe_systems', 'recipe_status_reserved']

    def update_params(self, d):
        super(RecipeWidget, self).update_params(d)
        d['recipe_systems'] = \
            make_link(url('../recipes/systems?recipe_id=%d' % d['recipe'].id),
                      d['recipe'].dyn_systems.count())
        d['recipe_status_reserved'] = TaskStatus.reserved
