# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import lxml.etree
from turbogears import expose, widgets

from bkr.server import identity
from bkr.server.CSV_import_export import import_csv
from bkr.server.widgets import HorizontalForm
from bkr.server.xmlrpccontroller import RPCRoot

__all__ = ['CSVImport']


class CSVImport(RPCRoot):
    exposed = False

    import_help_text = lxml.etree.fromstring(u'<span>Refer to the <a href="http://beaker-project.org/docs/'
                           'admin-guide/interface.html#import" target="_blank">'
                           'documentation</a> for details about the supported CSV format.</span>')

    upload = widgets.FileField(name='csv_file', label='Import CSV',
                               help_text=import_help_text)

    importform = HorizontalForm(
        'import',
        fields=[upload],
        action='import data',
        submit_text=u'Import CSV',
    )

    @expose(template='bkr.server.templates.form-post')
    @identity.require(identity.in_group('admin'))
    def csv_import(self, **kw):
        return dict(
            form=self.importform,
            title=u'CSV Import',
            action='./action_import',
            options={},
            value=kw,
        )

    @expose(template='bkr.server.templates.csv_import')
    @identity.require(identity.in_group('admin'))
    def action_import(self, csv_file, *args, **kw):
        return dict(log=import_csv(csv_file.file))
