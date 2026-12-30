# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import urllib.parse

from selenium.webdriver.common.by import By

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import check_task_search_results, search_systems_grid
from bkr.server.database import session
from bkr.server.model import RecipeTaskResult, TaskResult


class ExecutedTasksTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def assert_grid_shows(self, *recipetasks, **kwargs):
        b = self.browser
        grid = '//div[@id="%s"]//tbody' % kwargs.get("grid", "executed-tasks")
        b.find_element(By.XPATH, "%s[count(tr)=%s]" % (grid, len(recipetasks)))
        for recipetask in recipetasks:
            b.find_element(By.XPATH, '%s/tr/td[1]/a[text()="%s"]' % (grid, recipetask.t_id))

    def go_to_task(self, task):
        self.browser.get(get_server_base() + "tasks/%s" % task.id)

    def test_executed_tasks(self):
        with session.begin():
            tasks = [data_setup.create_task(), data_setup.create_task()]
            job = data_setup.create_completed_job(task_list=tasks)
        b = self.browser
        recipe = job.recipesets[0].recipes[0]
        self.go_to_task(tasks[0])
        self.assert_grid_shows(recipe.tasks[0])
        link = b.find_element(By.LINK_TEXT, str(recipe.distro_tree))
        self.assertEqual(
            get_server_base() + "distrotrees/%s" % recipe.distro_tree.id, link.get_attribute("href")
        )

    def test_duration_and_logs(self):
        started = datetime.datetime(2020, 1, 1, 10, 0, 0)
        with session.begin():
            task = data_setup.create_task()
            done, long_ago, day_long = [
                data_setup.create_completed_job(
                    task_name=task.name, task_start_time=started, finish_time=finished
                )
                .recipesets[0]
                .recipes[0]
                .tasks[0]
                for finished in (
                    started + datetime.timedelta(minutes=62, seconds=3),
                    started + datetime.timedelta(days=2, seconds=5),
                    started + datetime.timedelta(days=1, seconds=5),
                )
            ]
            running = (
                data_setup.create_running_job(task_name=task.name).recipesets[0].recipes[0].tasks[0]
            )
        b = self.browser
        self.go_to_task(task)
        self.assert_grid_shows(done, long_ago, day_long, running)

        def cell(recipetask, class_name):
            return b.find_element(
                By.XPATH,
                '//tr[td[1]/a/text()="%s"]/td[contains(@class, "%s")]'
                % (recipetask.t_id, class_name),
            )

        self.assertEqual("1:02:03", cell(done, "duration-cell").text)
        self.assertEqual("2 days, 0:00:05", cell(long_ago, "duration-cell").text)
        self.assertEqual("1 day, 0:00:05", cell(day_long, "duration-cell").text)
        self.assertIn("Time Remaining ", cell(running, "duration-cell").text)
        log = cell(done, "logs-cell").find_element(By.LINK_TEXT, "tasks/dummy.txt")
        self.assertEqual(
            get_server_base().rstrip("/") + done.logs[0].href, log.get_attribute("href")
        )
        self.assertEqual("", cell(running, "logs-cell").text)

    def test_openstack_instance(self):
        with session.begin():
            task = data_setup.create_task()
            recipe = data_setup.create_recipe(task_list=[task])
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe, virt=True)
        self.go_to_task(task)
        self.assert_grid_shows(recipe.tasks[0])
        cell = self.browser.find_element(By.CSS_SELECTOR, "#executed-tasks td.system-cell")
        self.assertIn("(OpenStack instance %s)" % recipe.resource.instance_id, cell.text)

    def test_results_open_and_close(self):
        with session.begin():
            task = data_setup.create_task()
            done = (
                data_setup.create_completed_job(task_name=task.name)
                .recipesets[0]
                .recipes[0]
                .tasks[0]
            )
            done.results.append(
                RecipeTaskResult(path=task.name + "/second", result=TaskResult.fail, score=42)
            )
            running = (
                data_setup.create_running_job(task_name=task.name).recipesets[0].recipes[0].tasks[0]
            )
        b = self.browser
        self.go_to_task(task)
        self.assert_grid_shows(running, done)

        def toggle(recipetask):
            b.find_element(
                By.XPATH,
                '//tr[td[1]/a/text()="%s"]//button[@aria-label="Results"]' % recipetask.t_id,
            ).click()

        toggle(done)
        rows = '//tr[td[1]/a/text()="%s"]/following-sibling::tr' % done.t_id
        first = b.find_element(By.XPATH, rows + '[1][td[2]="./"]')
        self.assertEqual(
            get_server_base().rstrip("/") + done.results[0].logs[0].href,
            first.find_element(By.LINK_TEXT, "result.txt").get_attribute("href"),
        )
        self.assertIn("Pass 0", first.text)
        self.assertIn("Fail 42", b.find_element(By.XPATH, rows + '[2][td[2]="second"]').text)
        toggle(done)
        self.assert_grid_shows(running, done)
        toggle(running)
        b.find_element(By.XPATH, '//tr[@class="task-result"]/td[text()="No results"]')

    def go_to_executed_tasks(self, **params):
        self.browser.get(
            get_server_base() + "tasks/executed?" + urllib.parse.urlencode(params, True)
        )

    def assert_search_box(self, value):
        self.assertEqual(
            value,
            self.browser.find_element(
                By.CSS_SELECTOR, ".grid-filter input[type=search]"
            ).get_attribute("value"),
        )

    def test_executed_tasks_page(self):
        with session.begin():
            task = data_setup.create_task()
            old, new = [
                data_setup.create_completed_job(
                    task_name=task.name, distro_tree=data_setup.create_distro_tree(osmajor=osmajor)
                )
                .recipesets[0]
                .recipes[0]
                for osmajor in ("BlueShoe9", "BlueShoe10")
            ]
        b = self.browser
        b.get(get_server_base() + "tasks/executed")
        b.find_element(By.XPATH, '//h1[text()="Executed Tasks"]')
        search_systems_grid(b, "name:%s" % task.name)
        self.assert_grid_shows(new.tasks[0], old.tasks[0], grid="grid")
        search_systems_grid(b, "name:%s osmajor:BlueShoe9" % task.name)
        self.assert_grid_shows(old.tasks[0], grid="grid")

    def test_ids_in_links_are_kept_when_searching(self):
        with session.begin():
            jobs = [data_setup.create_completed_job() for _ in range(3)]
        tasks = [job.recipesets[0].recipes[0].tasks[0] for job in jobs]
        b = self.browser
        self.go_to_executed_tasks(recipe_task_id=tasks[0].id)
        self.assert_grid_shows(tasks[0], grid="grid")
        self.go_to_executed_tasks(recipe_task_id=[tasks[0].id, tasks[1].id])
        self.assert_grid_shows(tasks[0], tasks[1], grid="grid")
        self.go_to_executed_tasks(job_id=[jobs[0].id, jobs[1].id])
        self.assert_grid_shows(tasks[0], tasks[1], grid="grid")
        search_systems_grid(b, "system:%s" % jobs[1].recipesets[0].recipes[0].resource.fqdn)
        self.assert_grid_shows(tasks[1], grid="grid")
        b.refresh()
        self.assert_grid_shows(tasks[1], grid="grid")

    def test_links_with_search_form_fields_still_work(self):
        with session.begin():
            task = data_setup.create_task()
            distro_tree = data_setup.create_distro_tree(osmajor="BlueShoe9", arch="ppc64")
            whiteboard = data_setup.unique_name("breakage lol '#&^!<%s")
            job = data_setup.create_completed_job(
                task_name=task.name, distro_tree=distro_tree, recipe_whiteboard=whiteboard
            )
            recipe = job.recipesets[0].recipes[0]
            recipe.tasks[0].version = "1.0-0"
            failed = data_setup.create_completed_job(
                task_name=task.name,
                result=TaskResult.fail,
                distro_tree=data_setup.create_distro_tree(osmajor="BlueShoe10", arch="i386"),
            )
        for name, value in [
            ("version", recipe.tasks[0].version),
            ("system", recipe.resource.fqdn[1:-1]),
            ("distro", distro_tree.distro.name[1:]),
            ("arch_id", distro_tree.arch.id),
            ("osmajor_id", distro_tree.distro.osversion.osmajor.id),
            ("whiteboard", whiteboard),
            ("status", "Completed"),
            ("result", "Pass"),
            ("recipe_id", recipe.id),
            ("system_id", recipe.resource.system.id),
            ("distro_id", distro_tree.distro.id),
            ("distro_tree_id", distro_tree.id),
            ("task_id", task.id),
        ]:
            self.go_to_executed_tasks(**{"task": task.name, "result": "Pass", name: value})
            self.assert_grid_shows(recipe.tasks[0], grid="grid")
        self.go_to_executed_tasks(task=task.name, is_failed=1, arch_id=0, system="")
        self.assert_grid_shows(failed.recipesets[0].recipes[0].tasks[0], grid="grid")
        self.go_to_executed_tasks(task=task.name)
        self.assert_search_box("name:%s" % task.name)

    def test_executed_tasks_system_filter(self):
        with session.begin():
            task = data_setup.create_task()
            system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            job = data_setup.create_completed_job(task_name=task.name, system=system)
            data_setup.create_completed_job(task_name=task.name)
        self.go_to_task(task)
        search_systems_grid(self.browser, "system:%s" % system.fqdn)
        self.assert_grid_shows(job.recipesets[0].recipes[0].tasks[0])

    def test_executed_tasks_guest_filter(self):
        with session.begin():
            task = data_setup.create_task()
            fqdn = "test_executed_tasks_guest_fqdn_filter.invalid"
            distro_tree = data_setup.create_distro_tree()
            recipe = data_setup.create_recipe(distro_tree=distro_tree, task_name=task.name)
            guestrecipe = data_setup.create_guestrecipe(
                host=recipe, task_name=task.name, distro_tree=distro_tree
            )
            data_setup.create_job_for_recipes([recipe, guestrecipe])
            data_setup.mark_recipe_running(recipe)
            data_setup.mark_recipe_running(guestrecipe, fqdn=fqdn)
        self.go_to_task(task)
        search_systems_grid(self.browser, "system:%s" % fqdn)
        self.assert_grid_shows(guestrecipe.tasks[0])

    def test_task_deleted(self):
        with session.begin():
            task = data_setup.create_task()
            recipes = [data_setup.create_recipe(task_name=task.name) for _ in range(2)]
            jobs = [data_setup.create_job_for_recipes([recipe]) for recipe in recipes]
        self.go_to_task(task)
        self.assert_grid_shows(recipes[0].tasks[0], recipes[1].tasks[0])
        with session.begin():
            jobs[0].deleted = utcnow()
        self.go_to_task(task)
        self.assert_grid_shows(recipes[1].tasks[0])

    def test_search_by_version(self):
        with session.begin():
            task = data_setup.create_task()
            old_recipe = data_setup.create_recipe(task_list=[task])
            data_setup.create_job_for_recipes([old_recipe])
            old_recipe.tasks[0].version = "1.0-0"
            recent_recipe = data_setup.create_recipe(task_list=[task])
            data_setup.create_job_for_recipes([recent_recipe])
            recent_recipe.tasks[0].version = "2.3-4"
        self.go_to_task(task)
        search_systems_grid(self.browser, "version:1.0-*")
        self.assert_grid_shows(old_recipe.tasks[0])


class Search(WebDriverTestCase):
    @classmethod
    def setUpClass(cls):
        with session.begin():
            cls.arch_one = "i386"
            cls.osmajor_one = "testosmajor"
            cls.task_one = data_setup.create_task(name="/a/a/a", exclude_arches=[cls.arch_one])
            cls.task_two = data_setup.create_task(name="/a/a/b", exclude_arches=[cls.arch_one])
            cls.task_three = data_setup.create_task(
                name="/a/a/c", exclude_osmajors=[cls.osmajor_one]
            )

    def setUp(self):
        self.browser = self.get_browser()

    def test_excluded_arch_is(self):
        b = self.browser
        b.get(get_server_base() + "tasks")
        b.find_element(By.CLASS_NAME, "search-query").send_keys("excluded_arch:%s" % self.arch_one)
        b.find_element(By.CLASS_NAME, "grid-filter").submit()
        check_task_search_results(
            b, absent=[self.task_three], present=[self.task_one, self.task_two]
        )

    def test_excluded_arch_is_not(self):
        b = self.browser
        b.get(get_server_base() + "tasks")
        b.find_element(By.CLASS_NAME, "search-query").send_keys("-excluded_arch:%s" % self.arch_one)
        b.find_element(By.CLASS_NAME, "grid-filter").submit()
        check_task_search_results(
            b, absent=[self.task_one, self.task_two], present=[self.task_three]
        )

    def test_osmajor_excluded_is(self):
        b = self.browser
        b.get(get_server_base() + "tasks")
        b.find_element(By.CLASS_NAME, "search-query").send_keys(
            "excluded_osmajor:%s" % self.osmajor_one
        )
        b.find_element(By.CLASS_NAME, "grid-filter").submit()
        check_task_search_results(
            b, absent=[self.task_one, self.task_two], present=[self.task_three]
        )

    def test_osmajor_excluded_is_not(self):
        b = self.browser
        b.get(get_server_base() + "tasks")
        b.find_element(By.CLASS_NAME, "search-query").send_keys(
            "-excluded_osmajor:%s" % self.osmajor_one
        )
        b.find_element(By.CLASS_NAME, "grid-filter").submit()
        check_task_search_results(
            b, absent=[self.task_three], present=[self.task_one, self.task_two]
        )
