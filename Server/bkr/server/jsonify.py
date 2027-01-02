# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
from decimal import Decimal

from flask.json.provider import DefaultJSONProvider


def _default(obj):
    if hasattr(obj, "__json__"):
        return obj.__json__()
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return str(obj)
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (set, frozenset)):
        return list(obj)
    if hasattr(obj, "_sa_class_manager"):
        return dict((k, v) for k, v in obj.__dict__.items() if not k.startswith("_sa_"))
    return DefaultJSONProvider.default(obj)


class BeakerJSONProvider(DefaultJSONProvider):
    default = staticmethod(_default)
