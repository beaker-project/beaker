# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
import os
import subprocess
import sysconfig

from bkr.common.helpers import ensure_str

log = logging.getLogger(__name__)


class CommandError(Exception):
    def __init__(self, command, status, stderr_output):
        Exception.__init__(
            self, "Command %r failed with exit status %s:\n%s" % (command, status, stderr_output)
        )
        self.status = status
        self.stderr_output = stderr_output


def run_command(command, args=None, ignore_stderr=False):
    cmdline = [os.path.join(sysconfig.get_path("scripts"), command)] + (args or [])
    p = subprocess.Popen(cmdline, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.communicate()
    out = ensure_str(out)
    err = ensure_str(err)
    if p.returncode:
        raise CommandError(cmdline, p.returncode, err)
    if not ignore_stderr:
        assert err == "", err
    else:
        log.debug("Command %r completed successfully with stderr:\n%s", cmdline, err)
    return out
