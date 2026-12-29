
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from turbogears import validators
from bkr.server.stdvars import jsonify_for_html
from turbogears.widgets.rpc import RPC
from turbogears import widgets
from turbogears.widgets import (Form, JSLink,
                                Widget, RepeatingFormField,
                                CompoundWidget, CSSLink)

from bkr.server.model import TaskStatus
from bkr.server.assets import get_assets_env
from bkr.server.helpers import make_link
from bkr.server.util import VALID_FQDN_REGEX, url
import logging


log = logging.getLogger(__name__)

class AutoCompleteTextField(widgets.AutoCompleteTextField):


    template="""
    <span xmlns:py="http://purl.org/kid/ns#" class="${field_class}">
    <script type="text/javascript">
        AutoCompleteManager${field_id} = new AutoCompleteManager('${field_id}', '${field_id}', null,
        '${search_controller}', '${search_param}', '${result_name}', ${str(only_suggest).lower()},
        '${show_spinner and tg.url('/tg_widgets/turbogears.widgets/spinner.gif') or None}',
        ${complete_delay}, ${str(take_focus).lower()}, ${min_chars});
        addLoadEvent(AutoCompleteManager${field_id}.initialize);
    </script>
    <input type="text" name="${name}" class="${field_class}" id="${field_id}"
        value="${value}" py:attrs="attrs"/>
    <img py:if="show_spinner" id="autoCompleteSpinner${field_id}"
        src="${tg.url('/tg_widgets/turbogears.widgets/spinnerstopped.png')}" alt=""/>
    <span class="autoTextResults" id="autoCompleteResults${field_id}"/>
    </span>
    """

class Hostname(validators.Regex):
    messages = {'invalid': 'The supplied value is not a valid hostname'}
    def __init__(self, **kwargs):
        super(Hostname, self).__init__(
            VALID_FQDN_REGEX, strip=True, **kwargs)

    def _to_python(self, value, state):
        # Hostnames are case-insensitive, so let's force it to lowercase here 
        # for consistency
        return super(Hostname, self)._to_python(value, state).lower()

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


class InlineForm(Form):
    template = 'bkr.server.templates.inline_form'

class InlineRemoteForm(RPC, InlineForm):

    # copied from turbogears.widgets.RemoteForm
    def update_params(self, d):
        super(InlineRemoteForm, self).update_params(d)
        d['form_attrs']['onSubmit'] = "return !remoteFormRequest(this, '%s', %s);" % (
            d.get("update", ''), jsonify_for_html(self.get_options(d)))


class NestedGrid(CompoundWidget):
    template = "bkr.server.templates.inner_grid" 
    params = ['inner_list']


class ProvisionForm(RepeatingFormField):
    pass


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
