# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

_NAMESPACES = {}


def register(namespace):
    def decorate(cls):
        _NAMESPACES[namespace] = cls()
        return cls

    return decorate


def expose(func):
    func.exposed = True
    return func
