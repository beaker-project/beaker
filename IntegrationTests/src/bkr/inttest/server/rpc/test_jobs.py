
# vim: set fileencoding=utf-8 :

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import unittest
import logging
from six.moves import xmlrpc_client
import datetime
from bkr.common.helpers import ensure_str
from bkr.server.database import session
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.inttest import data_setup
from bkr.server.model import Job, Distro, ConfigItem, User, TaskBase

class JobUploadTest(XmlRpcTestCase):

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password=u'password')
        self.server = self.get_server()
        self.server.auth.login_password(self.user.user_name, 'password')

    def test_ignore_missing_tasks(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with nonexistent task</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/asdf/notexist" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            ''',
            True # ignore_missing_tasks
        )
        self.assertTrue(job_tid.startswith('J:'))
        with session.begin():
            job = Job.by_id(int(job_tid[2:]))
            self.assertEqual(job.ttasks, 2) # not 3
            recipe = job.recipesets[0].recipes[0]
            self.assertEqual(len(recipe.tasks), 2)
            self.assertEqual(recipe.tasks[0].task.name, u'/distribution/check-install')
            # /asdf/notexist is silently dropped
            self.assertEqual(recipe.tasks[1].task.name, u'/distribution/reservesys')

    # https://bugzilla.redhat.com/show_bug.cgi?id=601170
    def test_error_message_lists_all_invalid_tasks(self):
        job_xml = '''
            <job>
                <whiteboard>job with multiple nonexistent tasks</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                            <distro_arch op="=" value="i386" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/asdf/notexist1" />
                        <task name="/asdf/notexist2" />
                        <task name="/asdf/notexist3" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            '''
        try:
            self.server.jobs.upload(job_xml)
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertTrue('/asdf/notexist1, /asdf/notexist2, /asdf/notexist3'
                    in e.faultString)

    def test_reject_expired_root_password(self):
        with session.begin():
            ConfigItem.by_name(u'root_password_validity').set(90,
                    user=User.by_user_name(data_setup.ADMIN_USER))
            self.user.root_password = 'donttellanyone'
            self.user.rootpw_changed = datetime.datetime.utcnow() - datetime.timedelta(days=99)
        job_xml = '''
            <job>
                <whiteboard>job for user with expired password</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                            <distro_arch op="=" value="i386" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            '''
        try:
            self.server.jobs.upload(job_xml)
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertTrue('root password has expired' in e.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=768167
    def test_doesnt_barf_on_xml_encoding_declaration(self):
        job_tid = self.server.jobs.upload(ensure_str(u'''<?xml version="1.0" encoding="utf-8"?>
            <job>
                <whiteboard>job with encoding in XML declaration яяя</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            '''))
        self.assertTrue(job_tid.startswith('J:'))

    def test_external_tasks(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with external task</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/example">
                            <fetch url="git://example.com/externaltasks/example#master"/>
                        </task>
                        <task>
                            <fetch url="git://example.com/externaltasks/example2#master"/>
                        </task>
                        <task name="/distribution/example3">
                            <fetch url="git://example.com/externaltasks#master"
                                   subdir="examples/3" />
                        </task>
                        <task>
                            <fetch url="git://example.com/externaltasks#master"
                                   subdir="examples/4" />
                        </task>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))
        with session.begin():
            job = TaskBase.get_by_t_id(job_tid)
            recipe = job.recipesets[0].recipes[0]
            self.assertEqual(len(recipe.tasks), 5)
            self.assertEqual(recipe.tasks[0].name, u'/distribution/check-install')
            self.assertEqual(recipe.tasks[0].task.name, u'/distribution/check-install')
            self.assertEqual(recipe.tasks[0].fetch_url, None)
            self.assertEqual(recipe.tasks[1].name, u'/distribution/example')
            self.assertEqual(recipe.tasks[1].task, None)
            self.assertEqual(recipe.tasks[1].fetch_url,
                     'git://example.com/externaltasks/example#master')
            self.assertEqual(recipe.tasks[2].name,
                    u'git://example.com/externaltasks/example2#master')
            self.assertEqual(recipe.tasks[2].task, None)
            self.assertEqual(recipe.tasks[2].fetch_url,
                    u'git://example.com/externaltasks/example2#master')
            self.assertEqual(recipe.tasks[3].name, u'/distribution/example3')
            self.assertEqual(recipe.tasks[3].task, None)
            self.assertEqual(recipe.tasks[3].fetch_url,
                    u'git://example.com/externaltasks#master')
            self.assertEqual(recipe.tasks[3].fetch_subdir, u'examples/3')
            self.assertEqual(recipe.tasks[4].name,
                    u'git://example.com/externaltasks#master examples/4')
            self.assertEqual(recipe.tasks[4].task, None)
            self.assertEqual(recipe.tasks[4].fetch_url,
                    u'git://example.com/externaltasks#master')
            self.assertEqual(recipe.tasks[4].fetch_subdir, u'examples/4')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1140912
    def test_invalid_user(self):
        job_xml = '''
            <job user="notexist">
                <whiteboard>job submitted for invalid user</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                            <distro_arch op="=" value="i386" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            '''
        try:
            self.server.jobs.upload(job_xml)
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertIn('notexist is not a valid user name', e.faultString)

    def test_ks_meta_syntax_error(self):
        with self.assertRaises(xmlrpc_client.Fault) as context:
            self.server.jobs.upload('''
                <job>
                    <whiteboard>job with ksmeta syntax error</whiteboard>
                    <recipeSet>
                        <recipe ks_meta="'">
                            <distroRequires>
                                <distro_name op="=" value="BlueShoeLinux5-5" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install"/>
                        </recipe>
                    </recipeSet>
                </job>
                ''')
        self.assertIn('Error parsing ks_meta: No closing quotation',
                context.exception.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=949777
    def test_valid_inventory_date(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with valid inventory date</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                           <system>
                              <last_inventoried op="&gt;" value="2010-10-10"/>
                           </system>
                           <system_type value="Machine"/>
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))

    # https://bugzilla.redhat.com/show_bug.cgi?id=883887
    def test_duplicate_packages_are_merged(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with duplicate packages</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <packages>
                            <package name="system-config-kdump"/>
                            <package name="system-config-kdump"/>
                        </packages>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))

    # https://bugzilla.redhat.com/show_bug.cgi?id=661652
    def test_job_with_excluded_task(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(arch=u'ia64')
            excluded_task = data_setup.create_task(exclude_arches=[u'ia64'])
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with excluded task</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="%s" />
                            <distro_arch op="=" value="ia64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE">
                            <params/>
                        </task>
                        <task name="%s" role="STANDALONE">
                            <params/>
                        </task>
                    </recipe>
                </recipeSet>
            </job>
            ''' % (distro_tree.distro.name, excluded_task.name))
        self.assertTrue(job_tid.startswith('J:'))

    # https://bugzilla.redhat.com/show_bug.cgi?id=730983
    def test_duplicate_notify_cc_addresses_are_merged(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with duplicate notify cc addresses</whiteboard>
                <notify>
                    <cc>person@example.invalid</cc>
                    <cc>person@example.invalid</cc>
                </notify>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))
        with session.begin():
            job = TaskBase.get_by_t_id(job_tid)
            self.assertEqual(job.cc, ['person@example.invalid'])

    # https://bugzilla.redhat.com/show_bug.cgi?id=784237
    def test_invalid_email_addresses_are_not_accepted_in_notify_cc(self):
        with self.assertRaises(xmlrpc_client.Fault) as context:
            self.server.jobs.upload('''
            <job>
                <whiteboard>job with invalid notify cc addresses</whiteboard>
                <notify>
                    <cc>asdf</cc>
                </notify>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertIn('Invalid e-mail address',
                context.exception.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=741170
    def test_doesnt_barf_on_xmlns(self):
        job_tid = self.server.jobs.upload('''
            <job>
                <whiteboard>job with namespace prefix declaration</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires xmlns:str="http://exslt.org/strings">
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1112131
    def test_preserves_arbitrary_xml_just_fine(self):
        arbitrary_xml = """
        <p:option xmlns:p="http://example.com/preserve">
          <closed/>
          <cdata attribute="bogus"><![CDATA[<sender>John Smith</sender>]]></cdata>
          <text>just text</text>
          <!-- comment -->
        </p:option>
        """
        job_tid = self.server.jobs.upload('''
            <job>
                %s
                <whiteboard>job with arbitrary XML in namespaces</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            ''' % arbitrary_xml)
        self.assertTrue(job_tid.startswith('J:'))
        with session.begin():
            job = TaskBase.get_by_t_id(job_tid)
            self.assertMultiLineEqual(arbitrary_xml.strip(), job.extra_xml.strip())

    # https://bugzilla.redhat.com/show_bug.cgi?id=869455
    # https://bugzilla.redhat.com/show_bug.cgi?id=896622
    def test_recipe_not_added_to_session_too_early(self):
        # These bugs are triggered by related entites of Recipe (ks_appends,
        # repos, and packages) pulling the recipe into the session too early.
        # So our test job XML has one of each on the recipe and its
        # guestrecipe, to cover all cases.
        job_tid = self.server.jobs.upload('''<?xml version="1.0" encoding="utf-8"?>
            <job>
                <whiteboard>job with package</whiteboard>
                <recipeSet>
                    <recipe>
                        <guestrecipe guestargs="--kvm" guestname="one">
                            <ks_appends>
                                <ks_append>append1</ks_append>
                            </ks_appends>
                            <packages>
                                <package name="package1" />
                            </packages>
                            <repos>
                                <repo name="repo1" url="http://example.com/" />
                            </repos>
                            <distroRequires>
                                <distro_name op="=" value="BlueShoeLinux5-5" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <ks_appends>
                            <ks_append>append2</ks_append>
                        </ks_appends>
                        <packages>
                            <package name="package2" />
                        </packages>
                        <repos>
                            <repo name="repo2" url="http://example.com/" />
                        </repos>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertTrue(job_tid.startswith('J:'))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1215020
    def test_xml_external_entities_are_rejected(self):
        with self.assertRaises(xmlrpc_client.Fault) as context:
            self.server.jobs.upload('''
            <!DOCTYPE foo [
            <!ELEMENT foo ANY >
            <!ENTITY xxe SYSTEM "file:///etc/passwd" >]>
            <job>
                <whiteboard>&xxe;</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
            ''')
        self.assertIn('XML entity with name &xxe; not permitted',
                context.exception.faultString)


class JobFilterTest(XmlRpcTestCase):

    def setUp(self):
        self.server = self.get_server()

    def test_can_filter_by_whiteboard(self):
        with session.begin():
            excluded_job = data_setup.create_completed_job(whiteboard=u'whiteboard')
            included_job = data_setup.create_completed_job(whiteboard=u'blackboard')
        result = self.server.jobs.filter(dict(whiteboard=u'blackboard'))
        self.assertItemsEqual(result, [included_job.t_id])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1229937
    def test_can_filter_by_whiteboard_in_combination_with_other_filters(self):
        with session.begin():
            job_owner = data_setup.create_user()
            excluded_job = data_setup.create_completed_job(whiteboard=u'blackboard')
            included_job = data_setup.create_completed_job(whiteboard=u'blackboard',
                    owner=job_owner)
        result = self.server.jobs.filter(
                dict(whiteboard=u'blackboard', owner=job_owner.user_name))
        self.assertItemsEqual(result, [included_job.t_id])
