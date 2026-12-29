# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import after_this_request, request
from six.moves import urllib

import bkr.common
from bkr.common.helpers import ensure_str, ensure_text
from bkr.server import identity, model
from bkr.server.app import app
from bkr.server.assets import get_assets_env
from bkr.server.flask_util import delete_flash_cookie
from bkr.server.motd import get_motd
from bkr.server.util import url


def none_to_empty(value):
    return u'' if value is None else value


app.jinja_env.finalize = none_to_empty


def beaker_version():
    return getattr(bkr.common, '__version__', 'devel-version')


def login_url():
    forward_url = urllib.parse.quote(request.path.encode('utf8'))
    if request.query_string:
        forward_url += '?%s' % ensure_str(request.query_string)
    return url('/login', forward_url=forward_url)


@app.context_processor
def page_context():
    """Return the variables which every page needs."""
    if 'tg_flash' in request.cookies:
        after_this_request(delete_flash_cookie)
    assets = get_assets_env()
    motd = get_motd()
    return {
        'beaker_version': beaker_version(),
        'css_urls': [url(css_url) for css_url in assets['css'].urls()],
        'device_classes': model.device_classes,
        'flash_message': request.cookies.get('tg_flash'),
        'identity': identity.current,
        'js_urls': [url('/static/javascript/jquery-2.0.2.min.js')]
                   + [url(js_url) for js_url in assets['js'].urls()],
        'login_url': login_url,
        'motd': ensure_text(motd) if motd else None,
        'url': url,
    }
