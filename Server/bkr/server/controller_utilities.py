
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from turbogears import widgets
from lxml.etree import Element
from cherrypy import request, response, HTTPError

import six
import logging
log = logging.getLogger("bkr.server.controllers")


def _custom_status(x):
    if x.is_dirty:
        e = Element('span', {'class': 'statusDirty'})
        e.text = u'Updating\u2026'
        return e
    e = Element('span', {'class' : 'status%s' % x.status})
    e.text = six.text_type(x.status)
    return e

def _custom_result(x):
    e = Element('span', {'class' : 'result%s' % x.result})
    e.text = six.text_type(x.result)
    return e


class SearchOptions:
    
    @classmethod
    def get_search_options_worker(cls,search,col_type):   
        return_dict = {}
        #Determine what field type we are dealing with. If it is Boolean, convert our values to 0 for False
        # and 1 for True
        if col_type.lower() == 'boolean':
            search['values'] = { 0:'False', 1:'True'}
            
        #Determine if we have search values. If we do, then we should only have the operators
        # 'is' and 'is not'.
        if search['values']:
            search['operators'] = filter(lambda x: x == 'is' or x == 'is not', search['operators'])         

        search['operators'].sort()
        return_dict['search_by'] = search['operators'] 
        return_dict['search_vals'] = search['values'] 
        return return_dict



class Utility:

    @classmethod
    def direct_column(cls,title,getter):
        """
        direct_column() will return a DataGrid Column and is intended to be used to generate 
        columns to be inserted into a grid.
        """
        col = widgets.DataGrid.Column(name=title, title=title, getter=getter)
        return col


def restrict_http_method(method):
    def outer(fn):
        def inner(*args, **kw):
            accepted_method = method.lower()
            request_method = request.method.lower()
            if not request_method == accepted_method:
                request_with = request.headers.get("X-Requested-With", None)
                err_msg = "Unable to call %s with method %s" % (fn, request_method.upper())
                if request_with == 'XMLHttpRequest':
                    response.status = 405
                    return [err_msg]
                else:
                    raise HTTPError(status=405, message=err_msg)
            else:
                return fn(*args, **kw)
        return inner
    return outer
