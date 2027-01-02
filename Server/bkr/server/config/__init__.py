# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


def get(key, default=None):
    from bkr.server.app import app

    return app.config.get(key, default)


def update(values):
    from bkr.server.app import app

    app.config.update(values)
