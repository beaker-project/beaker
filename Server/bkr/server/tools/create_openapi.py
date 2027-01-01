# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import sys
from argparse import ArgumentParser

from bkr.server.core.validation import api
from bkr.server.wsgi import app

__description__ = "Write the OpenAPI description of the JSON API to stdout"


def create_openapi() -> dict:
    """Return the OpenAPI description of all endpoints which use api.validate."""
    with app.app_context():
        return api.spec


def main() -> None:
    ArgumentParser(description=__description__).parse_args()
    json.dump(create_openapi(), sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
