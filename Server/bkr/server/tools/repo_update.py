# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import hashlib
import logging
import os
import sys
import tempfile
import urllib.parse
from optparse import OptionParser
from pathlib import Path

import requests
from lxml import etree
from requests.adapters import HTTPAdapter
from rpmrepo_metadata import RepositoryReader

from bkr.common import __version__
from bkr.common.helpers import ensure_str
from bkr.log import log_to_stream
from bkr.server.config import get
from bkr.server.model import OSMajor
from bkr.server.util import create_repo, load_config_or_exit

__description__ = "Script to update harness repos"

USAGE_TEXT = """ Usage: repo_update """

log = logging.getLogger(__name__)


def get_parser():
    usage = "usage: %prog [options]"
    parser = OptionParser(usage, description=__description__, version=__version__)
    parser.add_option(
        "--baseurl",
        "-b",
        default="https://beaker-project.org/yum/harness/",
        help="This should be url location of the repos",
    )
    parser.add_option("--basepath", "-d", default=None, help="Optionally specify the harness dest.")
    parser.add_option("-c", "--config-file", dest="configfile", default=None)
    parser.add_option("--debug", action="store_true", help="Show detailed progress information")
    return parser


def usage():
    print(USAGE_TEXT)
    sys.exit(-1)


# Use a single global requests.Session for this process
# for connection pooling.
requests_session = requests.Session()
requests_session.mount("https://", HTTPAdapter(max_retries=10))
requests_session.mount("http://", HTTPAdapter(max_retries=10))


# We distinguish this particular situation from other errors which may occur
# while fetching packages, because it's "expected" in some cases -- for example
# Atomic Host or RHVH which can be imported into Beaker, but cannot have
# harness packages and thus there will be no corresponding directory to
# download from.
class HarnessRepoNotFoundError(ValueError):
    pass


def _get(url):
    response = requests_session.get(url, timeout=60)
    response.raise_for_status()
    return response.content


def _checksum_matches(package, path):
    checksum_type, checksum = package.checksum
    with open(path, "rb") as f:
        return hashlib.file_digest(f, checksum_type).hexdigest() == checksum


def fetch_packages(repo_url):
    """Return the newest version of each binary package in the remote repository."""
    response = requests_session.get(
        urllib.parse.urljoin(repo_url, "repodata/repomd.xml"), timeout=60
    )
    if response.status_code != 200:
        raise HarnessRepoNotFoundError()

    with tempfile.TemporaryDirectory() as directory:
        repodata = Path(directory, "repodata")
        repodata.mkdir()
        (repodata / "repomd.xml").write_bytes(response.content)
        for data_type in ("primary", "filelists", "other"):
            location = etree.fromstring(response.content).find(
                "{*}data[@type='%s']/{*}location" % data_type
            )
            if location is None:
                raise ValueError("Repo %s has no %s metadata" % (repo_url, data_type))
            href = location.attrib["href"]
            url = urllib.parse.urljoin(repo_url, href)
            (repodata / os.path.basename(href)).write_bytes(_get(url))
        packages = list(RepositoryReader(directory).iter_packages())

    newest = {}
    for package in packages:
        key = (package.name, package.arch)
        if package.arch != "src" and (key not in newest or package.as_evr() > newest[key].as_evr()):
            newest[key] = package
    return list(newest.values())


def sync_repo(repo_url, output_dir):
    """Download the packages which are missing or damaged in the output directory."""
    packages = fetch_packages(repo_url)
    log.info("Syncing packages from %s to %s", repo_url, output_dir)
    os.makedirs(output_dir, exist_ok=True)
    for package in packages:
        dest = Path(output_dir, os.path.basename(package.location_href))
        if dest.exists():
            if _checksum_matches(package, dest):
                log.info("Skipping %s", dest)
                continue
            log.info("Unlinking bad package %s", dest)
            dest.unlink()
        log.info("Fetching %s", dest)
        partial = dest.with_name(dest.name + ".part")
        partial.write_bytes(_get(urllib.parse.urljoin(repo_url, package.location_href)))
        if not _checksum_matches(package, partial):
            partial.unlink()
            raise ValueError("Checksum of %s does not match" % package.location_href)
        Path(output_dir, ".new_files").touch()
        partial.rename(dest)


def update_repos(baseurl, basepath):
    # We only sync repos for the OS majors that have existing trees in the lab controllers.
    for osmajor in OSMajor.in_any_lab():
        # urlgrabber < 3.9.1 doesn't handle unicode urls
        osmajor = ensure_str(str(osmajor))
        dest = "%s/%s" % (basepath, osmajor)
        if os.path.islink(dest):
            continue  # skip symlinks
        try:
            sync_repo(urllib.parse.urljoin(baseurl, "%s/" % urllib.parse.quote(osmajor)), dest)
        except KeyboardInterrupt:
            raise
        except HarnessRepoNotFoundError:
            log.warning("Harness packages not found for OS major %s, ignoring", osmajor)
            continue
        flag_path = os.path.join(dest, ".new_files")
        if os.path.exists(flag_path):
            create_repo(dest)
            os.unlink(flag_path)


def main():
    parser = get_parser()
    opts, args = parser.parse_args()
    configfile = opts.configfile
    baseurl = opts.baseurl
    # The base URL is always a directory with a trailing slash
    if not baseurl.endswith("/"):
        baseurl += "/"
    load_config_or_exit(configfile)
    log_to_stream(sys.stderr, level=logging.DEBUG if opts.debug else logging.WARNING)
    if opts.basepath:
        basepath = opts.basepath
    else:
        basepath = get("basepath.harness")
    sys.exit(update_repos(baseurl=baseurl, basepath=basepath))


if __name__ == "__main__":
    main()
