# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from urllib.parse import quote, urlencode, urljoin
from urllib.request import urlopen

import lxml.etree
import rdflib.graph
import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base, with_transaction
from bkr.server.database import session
from bkr.server.model import Hypervisor, Key, Key_Value_String, System, SystemStatus


def atom_xpath(expr):
    return lxml.etree.XPath(expr, namespaces={"atom": "http://www.w3.org/2005/Atom"})


class TestSystemsAtomFeed(DatabaseTestCase):
    def feed_contains_system(self, feed, fqdn):
        xpath = atom_xpath('/atom:feed/atom:entry/atom:title[text()="%s"]' % fqdn)
        return len(xpath(feed))

    def system_count(self, feed):
        xpath = atom_xpath("count(/atom:feed/atom:entry)")
        return int(xpath(feed))

    def test_all_systems(self):
        with session.begin():
            systems = [data_setup.create_system() for _ in range(25)]
            removed_system = data_setup.create_system(status=SystemStatus.removed)

        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {"tg_format": "atom", "list_tgp_order": "-date_modified", "list_tgp_limit": "0"}
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertTrue(self.system_count(feed) >= 25, self.system_count(feed))
        for system in systems:
            self.assertTrue(self.feed_contains_system(feed, system.fqdn))
        self.assertFalse(self.feed_contains_system(feed, removed_system.fqdn))

    def test_removed_systems(self):
        with session.begin():
            system1 = data_setup.create_system(status=SystemStatus.removed)
            system2 = data_setup.create_system()

        feed_url = urljoin(
            get_server_base(),
            "removed?"
            + urlencode(
                {"tg_format": "atom", "list_tgp_order": "-date_modified", "list_tgp_limit": "0"}
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertEqual(
            self.system_count(feed),
            System.query.filter(System.status == SystemStatus.removed).count(),
        )
        self.assertTrue(self.feed_contains_system(feed, system1.fqdn))
        self.assertFalse(self.feed_contains_system(feed, system2.fqdn))

    def test_link_to_rdfxml(self):
        with session.begin():
            system = data_setup.create_system()
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {"tg_format": "atom", "list_tgp_order": "-date_modified", "list_tgp_limit": "0"}
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        href_xpath = atom_xpath(
            '/atom:feed/atom:entry[atom:title/text()="%s"]'
            '/atom:link[@rel="alternate" and @type="application/rdf+xml"]/@href' % system.fqdn
        )
        (href,) = href_xpath(feed)
        self.assertEqual(href, "%sview/%s?tg_format=rdfxml" % (get_server_base(), system.fqdn))

    def test_link_to_turtle(self):
        with session.begin():
            system = data_setup.create_system()
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {"tg_format": "atom", "list_tgp_order": "-date_modified", "list_tgp_limit": "0"}
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        href_xpath = atom_xpath(
            '/atom:feed/atom:entry[atom:title/text()="%s"]'
            '/atom:link[@rel="alternate" and @type="application/x-turtle"]/@href' % system.fqdn
        )
        (href,) = href_xpath(feed)
        self.assertEqual(href, "%sview/%s?tg_format=turtle" % (get_server_base(), system.fqdn))

    def test_filter_by_pool(self):
        with session.begin():
            data_setup.create_system(fqdn="nopool.system")
            pool = data_setup.create_system_pool()
            data_setup.create_system(fqdn="inpool.system").pools.append(pool)
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {
                    "tg_format": "atom",
                    "list_tgp_order": "-date_modified",
                    "systemsearch-0.table": "System/Pools",
                    "systemsearch-0.operation": "is",
                    "systemsearch-0.value": pool.name,
                }
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertFalse(self.feed_contains_system(feed, "nopool.system"))
        self.assertTrue(self.feed_contains_system(feed, "inpool.system"))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1217158
    def test_filter_by_group(self):
        # System groups became pools in Beaker 20.0 but we need to continue
        # supporting System/Group search (mapped to pools) for old clients.
        with session.begin():
            pool = data_setup.create_system_pool()
            nopool = data_setup.create_system()
            inpool = data_setup.create_system()
            inpool.pools.append(pool)
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {
                    "tg_format": "atom",
                    "systemsearch-0.table": "System/Group",
                    "systemsearch-0.operation": "is",
                    "systemsearch-0.value": pool.name,
                }
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertFalse(self.feed_contains_system(feed, nopool.fqdn))
        self.assertTrue(self.feed_contains_system(feed, inpool.fqdn))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1498804
    def test_filter_with_no_value(self):
        with session.begin():
            not_virtualised = data_setup.create_system()
            not_virtualised.hypervisor = None
            virtualised = data_setup.create_system()
            virtualised.hypervisor = Hypervisor.by_name("KVM")
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {
                    "tg_format": "atom",
                    "list_tgp_order": "-date_modified",
                    "list_tgp_limit": "0",
                    "systemsearch-0.table": "System/Hypervisor",
                    "systemsearch-0.operation": "is",
                }
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertFalse(self.feed_contains_system(feed, virtualised.fqdn))
        self.assertTrue(self.feed_contains_system(feed, not_virtualised.fqdn))

    def test_unknown_search_field_is_an_error(self):
        response = requests.get(
            get_server_base(),
            params={
                "tg_format": "atom",
                "systemsearch-0.table": "System/Nonsense",
                "systemsearch-0.operation": "is",
                "systemsearch-0.value": "foo",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual("Invalid search: System/Nonsense is", response.text)

    def test_search_box_and_form_searches_are_combined(self):
        with session.begin():
            vendor = data_setup.unique_name("vendor%s")
            system = data_setup.create_system(vendor=vendor, model="abc")
            data_setup.create_system(vendor=vendor, model="def")
        response = requests.get(
            get_server_base(),
            params={
                "tg_format": "atom",
                "q": "vendor:%s" % vendor,
                "systemsearch-0.table": "System/Model",
                "systemsearch-0.operation": "is",
                "systemsearch-0.value": "abc",
            },
        )
        response.raise_for_status()
        titles = atom_xpath("/atom:feed/atom:entry/atom:title/text()")(
            lxml.etree.fromstring(response.content)
        )
        self.assertEqual([system.fqdn], titles)

    # https://bugzilla.redhat.com/show_bug.cgi?id=690063
    def test_xml_filter(self):
        with session.begin():
            module_key = Key.by_name("MODULE")
            with_module = data_setup.create_system()
            with_module.key_values_string.extend(
                [Key_Value_String(module_key, "cciss"), Key_Value_String(module_key, "kvm")]
            )
            without_module = data_setup.create_system()
        feed_url = urljoin(
            get_server_base(),
            "?"
            + urlencode(
                {
                    "tg_format": "atom",
                    "list_tgp_order": "-date_modified",
                    "xmlsearch": '<key_value key="MODULE" />',
                }
            ),
        )
        feed = lxml.etree.parse(urlopen(feed_url)).getroot()
        self.assertTrue(self.feed_contains_system(feed, with_module.fqdn))
        self.assertTrue(not self.feed_contains_system(feed, without_module.fqdn))

    def test_login_is_required_for_my_systems(self):
        response = requests.get(
            get_server_base() + "mine", params={"tg_format": "atom"}, allow_redirects=False
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login?forward_url=", response.headers["Location"])

    def test_feed_accepts_the_search_of_the_page(self):
        with session.begin():
            vendor = data_setup.unique_name("vendor%s")
            system = data_setup.create_system(vendor=vendor)
            data_setup.create_system()
        response = requests.get(
            get_server_base(), params={"tg_format": "atom", "q": "vendor:%s" % vendor}
        )
        response.raise_for_status()
        titles = atom_xpath("/atom:feed/atom:entry/atom:title/text()")(
            lxml.etree.fromstring(response.content)
        )
        self.assertEqual([system.fqdn], titles)

    def test_feed_is_chosen_by_the_accept_header(self):
        response = requests.get(
            get_server_base() + "removed", headers={"Accept": "application/atom+xml"}
        )
        response.raise_for_status()
        self.assertTrue(response.headers["Content-Type"].startswith("application/atom+xml"))


class TestSystemViewRDF(DatabaseTestCase):
    @with_transaction
    def setUp(self):
        self.system_owner = data_setup.create_user()
        self.system = data_setup.create_system(owner=self.system_owner)

    def test_turtle(self):
        rdf_url = urljoin(
            get_server_base(),
            "view/%s?%s"
            % (quote(self.system.fqdn.encode("utf8")), urlencode({"tg_format": "turtle"})),
        )
        graph = rdflib.graph.Graph()
        graph.parse(data=urlopen(rdf_url).read(), format="n3")
        self.assertTrue(len(graph) >= 9)

    def test_rdfxml(self):
        rdf_url = urljoin(
            get_server_base(),
            "view/%s?%s"
            % (quote(self.system.fqdn.encode("utf8")), urlencode({"tg_format": "rdfxml"})),
        )
        graph = rdflib.graph.Graph()
        graph.parse(data=urlopen(rdf_url).read(), format="xml")
        self.assertTrue(len(graph) >= 9)
