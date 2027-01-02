# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import os
from importlib.util import find_spec

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "sphinx.ext.todo",
    "sphinx.ext.extlinks",
]
with_server = find_spec("bkr.server") is not None
with_server_api = with_server and find_spec("sphinxcontrib.httpdomain") is not None
if with_server_api:
    extensions += ["sphinxcontrib.httpdomain", "sphinxcontrib.autohttp.flask"]
master_doc = "index"
project = "Beaker"
copyright = "2013-2019 Red Hat, Inc."

try:
    import bkr.common

    release = bkr.common.__version__
    version = ".".join(release.split(".")[:2])
except ImportError:
    release = "dev"
    version = "dev"

import warnings

html_title = "Beaker %s" % version
html_short_title = "Beaker"
html_use_index = False
html_domain_indices = False

# subcommands are automatically generated, see extension below
man_pages = [
    (
        "man/bkr",
        "bkr",
        "Beaker client",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        1,
    ),
    (
        "man/bkr-workflow-xslt",
        "bkr-workflow-xslt",
        "XSLT-based Beaker job generator",
        ["David Sommerseth <davids@redhat.com>"],
        1,
    ),
    (
        "man/beaker-wizard",
        "beaker-wizard",
        "Tool to ease the creation of a new Beaker task",
        ["Petr Splichal <psplicha@redhat.com>"],
        1,
    ),
]
man_server_pages = [
    (
        "admin-guide/man/beaker-import",
        "beaker-import",
        "Import distros",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
    (
        "admin-guide/man/beaker-create-kickstart",
        "beaker-create-kickstart",
        "Generate Anaconda kickstarts",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
    (
        "admin-guide/man/beaker-create-ipxe-image",
        "beaker-create-ipxe-image",
        "Generate and upload iPXE boot image to Glance",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
    (
        "admin-guide/man/beaker-init",
        "beaker-init",
        "Initialize and populate the Beaker database",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
    (
        "admin-guide/man/beaker-repo-update",
        "beaker-repo-update",
        "Update cached harness packages",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
    (
        "admin-guide/man/beaker-usage-reminder",
        "beaker-usage-reminder",
        "Send Beaker usage reminder",
        ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
        8,
    ),
]
if with_server:
    man_pages += man_server_pages
man_show_urls = True

latex_documents = [
    (
        "admin-guide/index",
        "admin-guide.tex",
        "Beaker Administration Guide",
        "Red Hat, Inc.",
        "manual",
    ),
    ("user-guide/index", "user-guide.tex", "Beaker User Guide", "Red Hat, Inc.", "manual"),
]

intersphinx_mapping = {
    "python": ("http://docs.python.org/", None),
    "beakerdev": ("http://beaker-project.org/dev", None),
}
extlinks = {
    "issue": ("https://bugzilla.redhat.com/show_bug.cgi?id=%s", "#%s"),
}

if not with_server_api:
    exclude_patterns = ["server-api/*.rst"]

# This config is also a Sphinx extension with some Beaker-specific customisations:

import re
import sys


def strip_decorator_args(app, what, name, obj, options, signature, return_annotation):
    """
    Sphinx handler for autodoc-process-signature event, to strip out the weird
    arguments which appear on functions decorated by TurboGears.
    """
    if what in ("function", "method"):
        assert signature.startswith("(")
        assert signature.endswith(")")
        args = [arg.strip() for arg in signature[1:-1].split(",")]
        fixed_args = [
            arg for arg in args if arg not in ("*_decorator__varargs", "**_decorator__kwargs")
        ]
        fixed_signature = "(%s)" % ", ".join(fixed_args)
        return (fixed_signature, return_annotation)
    return None


def find_client_subcommands():
    from bkr.client.main import BeakerCommandContainer

    command_container = BeakerCommandContainer({})
    for cmd_name in command_container:
        if cmd_name in ["help", "help-admin"]:
            continue
        command = command_container[cmd_name]
        module = sys.modules[command.__module__]
        if not module.__doc__:
            continue
        yield (cmd_name, command, module)


def _get_title_from_docstring(docstring):
    # There seems to be no good way to parse a Sphinx specific
    # rst string. docutils.core.publish_string cannot do it, and I
    # don't know what can, so we will have to continue grabbing the first
    # line that looks like a title
    for line in docstring.splitlines():
        line.strip()
        # Skip empty lines and directives
        if not line:
            continue
        if line.startswith(".."):
            continue
        # First line we find should be the title
        title = line
        break
    return title


def generate_subcommand_list(app):
    subcommand_list = []
    for cmd_name, cmd, module in find_client_subcommands():
        man_entry_name = "bkr-%s" % cmd_name
        subcommand_list_entry = [man_entry_name]
        docstring = module.__doc__
        title = _get_title_from_docstring(docstring)
        # Get the descriptive text from the title
        match = re.search("bkr %s: (.+)$" % cmd_name, title)
        if match:
            try:
                title_description = match.group(1)
                subcommand_list_entry.append(title_description)
            except IndexError:
                pass
        # Ideally we should have the man entry name, and the description
        if len(subcommand_list_entry) < 2:
            warnings.filterwarnings(
                "always",
                "Cannot find command description for %s, not adding it to bkr.rst" % cmd_name,
            )
        subcommand_list.append(subcommand_list_entry)
    # Write bkr.rst subcommands
    subcommands_path = os.path.join(app.srcdir, "man", "subcommands.rst")
    with open(subcommands_path, "w") as command_file:
        command_file.write(":orphan:\n\n")
        command_file.write(
            ".. This file is autogenerated with commands found in bkr.client.commands\n\n"
        )
        command_file.write("Subcommands\n***********\n\n")
        # Sort by command name
        subcommand_list = sorted(
            subcommand_list, key=lambda subcommand_list_entry: subcommand_list_entry[0]
        )
        for subcommand_list_entry in subcommand_list:
            man_text = subcommand_list_entry[0]
            desc = ""
            if len(subcommand_list_entry) == 2:
                desc = subcommand_list_entry[1]
            command_file.write("* :manpage:`%s(1)` -- %s\n" % (man_text, desc))


def generate_client_subcommand_docs(app):
    """
    Finds Beaker client subcommand modules matching bkr.client.commands.cmd_*
    and creates a Sphinx document for each one.
    """
    for cmd_name, cmd, module in find_client_subcommands():
        generate_client_subcommand_doc(app, cmd_name, module)


def generate_client_subcommand_doc(app, name, module):
    docname = "bkr-%s" % name
    doc = module.__doc__
    doctitle = _get_title_from_docstring(doc)
    doc = ".. GENERATED FROM %s, DO NOT EDIT THIS FILE\n%s" % (module.__file__, doc)
    outpath = os.path.join(app.srcdir, "man", "%s.rst" % docname)
    # only write it if the contents have changed, this helps conditional builds
    if not os.path.exists(outpath) or open(outpath).read() != doc:
        open(outpath, "w").write(doc)
    description = doctitle.split(":", 1)[1].strip()
    app.config.man_pages.append(
        (
            "man/%s" % docname,
            docname,
            description,
            ["The Beaker team <beaker-devel@lists.fedorahosted.org>"],
            1,
        )
    )


def setup(app):
    app.setup_extension("sphinx.ext.autodoc")
    app.connect("autodoc-process-signature", strip_decorator_args)
    app.connect("builder-inited", generate_client_subcommand_docs)
    app.connect("builder-inited", generate_subcommand_list)
