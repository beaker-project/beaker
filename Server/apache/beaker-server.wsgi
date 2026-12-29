import sys
sys.stdout = sys.stderr

import os
os.environ['PYTHON_EGG_CACHE'] = '/var/www/.python-eggs'

from bkr.server.wsgi import application

from bkr.log import log_to_syslog
log_to_syslog('beaker-server')
