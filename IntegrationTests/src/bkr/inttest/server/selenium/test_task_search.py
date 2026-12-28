
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import check_task_search_results, search_systems_grid
from bkr.inttest import data_setup, get_server_base, DatabaseTestCase
from bkr.server.database import session
from bkr.server.model import OSMajor
from bkr.server.legacy.tasks import Tasks

class ExecutedTasksTest(WebDriverTestCase):

    def setUp(self):
        self.browser = self.get_browser()

    def check_recipetask_present_in_results(self, recipetask):
        return self.browser.find_element_by_xpath("//div[@id='task_items']//"
                "a[normalize-space(text())='%s']" % recipetask.t_id)

    def assert_grid_shows(self, *recipetasks):
        b = self.browser
        b.find_element_by_xpath('//div[@id="executed-tasks"]//tbody[count(tr)=%s]'
                                % len(recipetasks))
        for recipetask in recipetasks:
            b.find_element_by_xpath('//div[@id="executed-tasks"]//tbody/tr/td[1]/a[text()="%s"]'
                                    % recipetask.t_id)

    def go_to_task(self, task):
        self.browser.get(get_server_base() + 'tasks/%s' % task.id)

    def test_executed_tasks(self):
        with session.begin():
            tasks = [data_setup.create_task(), data_setup.create_task()]
            job = data_setup.create_completed_job(task_list=tasks)
        b = self.browser
        recipe = job.recipesets[0].recipes[0]
        self.go_to_task(tasks[0])
        self.assert_grid_shows(recipe.tasks[0])
        link = b.find_element_by_link_text(str(recipe.distro_tree))
        self.assertEqual(get_server_base() + 'distrotrees/%s' % recipe.distro_tree.id,
                         link.get_attribute('href'))

        b.get(get_server_base() + 'tasks/executed?recipe_task_id=%s' % recipe.tasks[0].id)
        self.check_recipetask_present_in_results(recipe.tasks[0])
        b.get(get_server_base() + 'tasks/executed?recipe_task_id=%s&recipe_task_id=%s'
              % (recipe.tasks[1].id, recipe.tasks[0].id))
        self.check_recipetask_present_in_results(recipe.tasks[0])
        self.check_recipetask_present_in_results(recipe.tasks[1])

    # https://bugzilla.redhat.com/show_bug.cgi?id=840720
    def test_executed_tasks_family_sorting(self):
        with session.begin():
            task = data_setup.create_task()
            data_setup.create_completed_job(task_name=task.name,
                    distro_tree=data_setup.create_distro_tree(osmajor=u'BlueShoe10'))
            data_setup.create_completed_job(task_name=task.name,
                    distro_tree=data_setup.create_distro_tree(osmajor=u'BlueShoe9'))
            # plus one that is never used
            OSMajor.lazy_create(osmajor=u'neverused666')
        b = self.browser
        b.get(get_server_base() + 'tasks/executed')
        options = [element.text for element in
                b.find_elements_by_xpath("//select[@name='osmajor_id']/option")]
        self.assertTrue(options.index('BlueShoe9') < options.index('BlueShoe10'), options)
        self.assertTrue('neverused666' not in options, options)

    def test_executed_tasks_system_filter(self):
        with session.begin():
            task = data_setup.create_task()
            system = data_setup.create_system(
                    lab_controller=data_setup.create_labcontroller())
            job = data_setup.create_completed_job(task_name=task.name,
                    system=system)
            data_setup.create_completed_job(task_name=task.name)
        self.go_to_task(task)
        search_systems_grid(self.browser, u'system:%s' % system.fqdn)
        self.assert_grid_shows(job.recipesets[0].recipes[0].tasks[0])

    def test_executed_tasks_guest_filter(self):
        with session.begin():
            task = data_setup.create_task()
            fqdn = 'test_executed_tasks_guest_fqdn_filter.invalid'
            distro_tree = data_setup.create_distro_tree()
            recipe = data_setup.create_recipe(distro_tree=distro_tree, task_name=task.name)
            guestrecipe = data_setup.create_guestrecipe(host=recipe,
                    task_name=task.name, distro_tree=distro_tree)
            data_setup.create_job_for_recipes([recipe, guestrecipe])
            data_setup.mark_recipe_running(recipe)
            data_setup.mark_recipe_running(guestrecipe, fqdn=fqdn)
        self.go_to_task(task)
        search_systems_grid(self.browser, u'system:%s' % fqdn)
        self.assert_grid_shows(guestrecipe.tasks[0])

    def test_task_deleted(self):
        with session.begin():
            task = data_setup.create_task()
            recipes = [data_setup.create_recipe(task_name=task.name) for _ in range(2)]
            jobs = [data_setup.create_job_for_recipes([recipe]) for recipe in recipes]
        self.go_to_task(task)
        self.assert_grid_shows(recipes[0].tasks[0], recipes[1].tasks[0])
        with session.begin():
            jobs[0].deleted = datetime.datetime.utcnow()
        self.go_to_task(task)
        self.assert_grid_shows(recipes[1].tasks[0])

    def test_search_by_version(self):
        with session.begin():
            task = data_setup.create_task()
            old_recipe = data_setup.create_recipe(task_list=[task])
            data_setup.create_job_for_recipes([old_recipe])
            old_recipe.tasks[0].version = u'1.0-0'
            recent_recipe = data_setup.create_recipe(task_list=[task])
            data_setup.create_job_for_recipes([recent_recipe])
            recent_recipe.tasks[0].version = u'2.3-4'
        self.go_to_task(task)
        search_systems_grid(self.browser, u'version:1.0-*')
        self.assert_grid_shows(old_recipe.tasks[0])

class Search(WebDriverTestCase):

    @classmethod
    def setUpClass(cls):
        with session.begin():
            cls.arch_one = u'i386'
            cls.osmajor_one = u'testosmajor'
            cls.task_one = data_setup.create_task(name=u'/a/a/a', exclude_arches=[cls.arch_one])
            cls.task_two = data_setup.create_task(name=u'/a/a/b', exclude_arches=[cls.arch_one])
            cls.task_three = data_setup.create_task(name=u'/a/a/c', exclude_osmajors=[cls.osmajor_one])

    def setUp(self):
        self.browser = self.get_browser()

    def test_excluded_arch_is(self):
        b = self.browser
        b.get(get_server_base() + 'tasks')
        b.find_element_by_class_name('search-query').send_keys('excluded_arch:%s' % self.arch_one)
        b.find_element_by_class_name('grid-filter').submit()
        check_task_search_results(b, absent=[self.task_three],
                present=[self.task_one, self.task_two])

    def test_excluded_arch_is_not(self):
        b = self.browser
        b.get(get_server_base() + 'tasks')
        b.find_element_by_class_name('search-query').send_keys('-excluded_arch:%s' % self.arch_one)
        b.find_element_by_class_name('grid-filter').submit()
        check_task_search_results(b, absent=[self.task_one, self.task_two],
                present=[self.task_three])

    def test_osmajor_excluded_is(self):
        b = self.browser
        b.get(get_server_base() + 'tasks')
        b.find_element_by_class_name('search-query').send_keys('excluded_osmajor:%s' % self.osmajor_one)
        b.find_element_by_class_name('grid-filter').submit()
        check_task_search_results(b, absent=[self.task_one, self.task_two],
                present=[self.task_three])

    def test_osmajor_excluded_is_not(self):
        b = self.browser
        b.get(get_server_base() + 'tasks')
        b.find_element_by_class_name('search-query').send_keys('-excluded_osmajor:%s' % self.osmajor_one)
        b.find_element_by_class_name('grid-filter').submit()
        check_task_search_results(b, absent=[self.task_three],
                present=[self.task_one, self.task_two])



class TaskSearchControllerTest(DatabaseTestCase):

    def get_task_query(self, kw, filter_on_recipe_task_ids=True):
        t = Tasks()
        if filter_on_recipe_task_ids:
            kw['recipe_task_id'] = [r.id for r in self.recipe_tasks]
        ret = t._do_search({}, **kw)
        return ret['tasks']

    def assert_result_counts_match(self, search_key, items):
        for [id, count] in [[x, items.count(x)] for x in set(items)]:
            query = self.get_task_query({search_key: id})
            self.assertEqual(count, query.count())

    # Tests to ensure there are no regressions from query refactor
    # https://bugzilla.redhat.com/show_bug.cgi?id=1224848
    def test_search_api_directly(self):
        with session.begin():
            self.arch_one = u'i386'
            self.osmajor_one = u'testosmajor'
            self.task_one = data_setup.create_task(name=u'/a/b/a', exclude_arches=[self.arch_one])
            self.task_two = data_setup.create_task(name=u'/a/b/b', exclude_arches=[self.arch_one])
            self.task_three = data_setup.create_task(name=u'/a/b/c', exclude_osmajors=[self.osmajor_one])
            data_setup.create_completed_job(task_list=[self.task_one, self.task_two, self.task_three])
            self.recipe_tasks = []
            for id in [t.id for t in [self.task_one, self.task_two, self.task_three]]:
                self.recipe_tasks.extend(self.get_task_query({'task_id': id}, False).all())

        all_tasks = self.recipe_tasks
        self.assertEqual(3, len(all_tasks))

        self.assert_result_counts_match('distro_tree_id', [t.recipe.distro_tree.id for t in all_tasks])
        self.assert_result_counts_match('distro_id', [t.recipe.distro_tree.distro.id for t in all_tasks])
        self.assert_result_counts_match('distro', [t.recipe.distro_tree.distro.name for t in all_tasks])
        self.assert_result_counts_match('arch_id', [t.recipe.distro_tree.arch_id for t in all_tasks])
        self.assert_result_counts_match('task_id', [t.task_id for t in all_tasks])
        self.assert_result_counts_match('task', [t.name for t in all_tasks])
        self.assert_result_counts_match('status', [t.status for t in all_tasks])
        self.assert_result_counts_match('result', [t.result for t in all_tasks])
        self.assert_result_counts_match('osmajor_id', [t.recipe.distro_tree.distro.osversion.osmajor_id for t in all_tasks])

        self.assertEqual(0, self.get_task_query({'is_failed': True}).count())

        self.assertEqual(0, self.get_task_query({'whiteboard': 'foo'}).count())
        self.assertEqual(3, self.get_task_query({'whiteboard': None}).count())

        system = all_tasks[0].recipe.resource.system
        self.assertEqual(3, self.get_task_query({'system': system.fqdn}).count())
        self.assertEqual(3, self.get_task_query({'system_id': system.id}).count())
