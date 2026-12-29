
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import sys
from datetime import datetime

from flask import Response, request
from formencode.api import Invalid
from six.moves.xmlrpc_client import Fault, dumps, loads

from bkr.server import identity
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.rpc import _NAMESPACES

log = logging.getLogger(__name__)


class XMLRPCMethodDoesNotExist(TypeError):
    pass


def _resolve(method):
    namespace, _, name = method.rpartition('.')
    obj = _NAMESPACES.get(namespace)
    func = getattr(obj, name, None)
    if obj is None or func is None or not getattr(func, 'exposed', False):
        raise XMLRPCMethodDoesNotExist(method)
    return func


@app.route('/RPC2', methods=['POST'], strict_slashes=False)
@app.route('/client/', methods=['POST'], strict_slashes=False)
def rpc2():
    params, method = loads(request.get_data(), use_datetime=True)
    if method.startswith('auth.'):
        description = method
    else:
        description = '%s %s' % (method, str(params)[:50])
    log.debug('Handling %s', description)
    start = datetime.utcnow()
    try:
        if method == 'RPC2':
            raise AssertionError("method cannot be 'RPC2'")
        result = _resolve(method)(*params)
        body = dumps((result,), methodresponse=1, allow_none=True)
        session.flush()
    except identity.IdentityFailure as e:
        session.rollback()
        body = dumps(Fault(1, '%s: %s' % (e.__class__, e)))
    except Fault as fault:
        session.rollback()
        log.exception('Error handling XML-RPC method')
        body = dumps(fault)
    except XMLRPCMethodDoesNotExist as e:
        session.rollback()
        body = dumps(Fault(1,
                'XML-RPC method %s not implemented by this server' % e.args[0]))
    except Invalid as e:
        session.rollback()
        body = dumps(Fault(1, str(e)))
    except Exception:
        session.rollback()
        log.exception('Error handling XML-RPC method')
        body = dumps(Fault(1, '%s:%s' % sys.exc_info()[:2]))
    log.debug('Time: %s %s', datetime.utcnow() - start, description)
    return Response(body, content_type='text/xml')
