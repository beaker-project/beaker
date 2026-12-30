# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import base64
import hashlib

from bkr.inttest import data_setup
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server.model import session


class LogUploadXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.lc.user.password = "logmein"
            job = data_setup.create_job()
            self.recipe = job.recipesets[0].recipes[0]
            session.flush()
            self.recipe.logs = []
        self.server = self.get_server()

    def test_register_recipe_log(self):
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        self.server.recipes.register_file(
            "http://myserver/log.txt", self.recipe.id, "/", "log.txt", ""
        )
        with session.begin():
            session.refresh(self.recipe)
            self.assertEqual(len(self.recipe.logs), 1, self.recipe.logs)
            self.assertEqual(self.recipe.logs[0].path, "/")
            self.assertEqual(self.recipe.logs[0].filename, "log.txt")
            self.assertEqual(self.recipe.logs[0].server, "http://myserver/log.txt")
        # Register it again with a different URL
        self.server.recipes.register_file(
            "http://elsewhere/log.txt", self.recipe.id, "/", "log.txt", ""
        )
        with session.begin():
            session.refresh(self.recipe)
            self.assertEqual(len(self.recipe.logs), 1, self.recipe.logs)
            self.assertEqual(self.recipe.logs[0].path, "/")
            self.assertEqual(self.recipe.logs[0].filename, "log.txt")
            self.assertEqual(self.recipe.logs[0].server, "http://elsewhere/log.txt")
