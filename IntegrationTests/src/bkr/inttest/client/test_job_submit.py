# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from importlib.resources import files

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientError, ClientTestCase, create_client_config, run_client
from bkr.server.database import session
from bkr.server.model import Job


class JobSubmitTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        data_setup.create_product(product_name="the_product")
        data_setup.create_group(group_name="somegroup")
        self.user_foo = data_setup.create_user(password="foo")
        self.user_bar = data_setup.create_user(password="bar")
        self.bot = data_setup.create_user(password="bot")
        # Add bot as delegate submission of foo
        self.user_foo.add_submission_delegate(self.bot, service="testdata")

    def test_submit_job(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(group_name="somegroup")
            group.add_member(user)

        # Test submitting on behalf of user's group
        config = create_client_config(username=user.user_name, password="password")
        out = run_client(
            [
                "bkr",
                "job-submit",
                str(files("bkr.inttest").joinpath("complete-job.xml")),
            ],
            config=config,
        )
        self.assertTrue(out.startswith("Submitted:"), out)

    def test_missing_distro_and_distroRequires_element(self):
        faulty_xml = """<job>
                <whiteboard>job with encoding in XML declaration</whiteboard>
                <recipeSet>
                    <recipe>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """
        with self.assertRaises(ClientError) as cm:
            run_client(["bkr", "job-submit", "-"], input=faulty_xml)
        self.assertIn(
            "You must define either <distroRequires/> or <distro/> element", str(cm.exception)
        )

    def job_xml_with_encoding(self, encoding, funny_chars):
        return (
            """<?xml version="1.0" encoding="%s"?>
            <job>
                <whiteboard>job with encoding in XML declaration %s</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_family op="=" value="BlueShoeLinux5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """
            % (encoding, funny_chars)
        ).encode(encoding)

    # https://bugzilla.redhat.com/show_bug.cgi?id=768167
    def test_doesnt_barf_on_xml_encoding_declaration(self):
        out = run_client(
            ["bkr", "job-submit", "-"], input=self.job_xml_with_encoding("UTF-8", "яяя")
        )
        self.assertTrue(out.startswith("Submitted:"), out)
        out = run_client(
            ["bkr", "job-submit", "-"], input=self.job_xml_with_encoding("ISO-8859-1", "äóß")
        )
        self.assertTrue(out.startswith("Submitted:"), out)
        # This should work, but it seems to be a bug in xml.dom.minidom:
        # http://bugs.python.org/issue15877
        # out = run_client(['bkr', 'job-submit', '-'],
        #        input=self.job_xml_with_encoding('ISO-2022-JP', u'日本語'))
        # self.assertTrue(out.startswith('Submitted:'), out)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1142714
    def test_no_args_reads_from_stdin(self):
        jobxml = """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_family op="=" value="BlueShoeLinux5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """
        out = run_client(["bkr", "job-submit"], input=jobxml)
        self.assertIn("Submitted: ['J:", out)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1215138
    def test_delegate_submission_fails(self):
        user_bar_name = self.user_bar.user_name
        bot_name = self.bot.user_name
        with self.assertRaises(ClientError) as cm:
            run_client(
                [
                    "bkr",
                    "job-submit",
                    "--username",
                    bot_name,
                    "--password",
                    "bot",
                    "--job-owner",
                    user_bar_name,
                ],
                input=self.job_xml_with_encoding("UTF-8", "яяя"),
            )
        error = cm.exception
        msg = "%s is not a valid submission delegate for %s" % (bot_name, user_bar_name)
        self.assertTrue(msg in str(error))

    def test_can_delegate_submission(self):
        user_foo_name = self.user_foo.user_name
        bot_name = self.bot.user_name
        out = run_client(
            [
                "bkr",
                "job-submit",
                "--username",
                bot_name,
                "--password",
                "bot",
                "--job-owner",
                user_foo_name,
            ],
            input=self.job_xml_with_encoding("UTF-8", "яяя"),
        )
        self.assertTrue("Submitted:" in out)
        last_job = Job.query.order_by(Job.id.desc()).limit(1).one()
        self.assertEqual(user_foo_name, last_job.owner.user_name)
