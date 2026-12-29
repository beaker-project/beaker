
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import glob
import hashlib
import io
import json
import os
import posixpath
import re
import subprocess
import tempfile
import threading

import six

from bkr.common import __version__
from bkr.server import config

CSS_LIBRARIES = [
    'bootstrap/docs/assets/css/bootstrap.css',
    'bootstrap/docs/assets/css/bootstrap-responsive.css',
    'font-awesome/css/font-awesome.css',
    'bootstrap-datepicker/css/datepicker.css',
    'bootstrap-select/dist/css/bootstrap-select.css',
]

LESS_SOURCES = [
    '*.less',
    'bootstrap/less/*.less',
    'font-awesome/less/*.less',
]

TEMPLATES = [
    'jst/*/*.html',
    'jst/*.html',
]

JS_LIBRARIES = [
    'bootstrap/js/bootstrap-transition.js',
    'bootstrap/js/bootstrap-modal.js',
    'bootstrap/js/bootstrap-dropdown.js',
    'bootstrap/js/bootstrap-tab.js',
    'bootstrap/js/bootstrap-alert.js',
    'bootstrap/js/bootstrap-button.js',
    'bootstrap/js/bootstrap-collapse.js',
    'bootstrap/js/bootstrap-affix.js',
    'bootstrap/js/bootstrap-tooltip.js',
    'bootstrap/js/bootstrap-popover.js',
    'typeahead.js/dist/typeahead.js',
    'bootstrap-datepicker/js/bootstrap-datepicker.js',
    'bootstrap-select/js/bootstrap-select.js',
    'bootstrap-growl/jquery.bootstrap-growl.js',
    'bootbox/bootbox.js',
    'moment/moment.js',
    'moment-duration-format/lib/moment-duration-format.js',
    'URI.js/src/URI.js',
    'underscore/underscore.js',
    'backbone/backbone.js',
    'backbone-pageable/lib/backbone-pageable.js',
    'backgrid/lib/backgrid.js',
    'marked/lib/marked.js',
]

JS_FILES = [
    'local-datetime.js',
    'link-tabs-to-anchor.js',
    'xhr-error.js',
    'beaker-backgrid.js',
    'beaker-typeaheads.js',
    'beaker-bootbox.js',
    'beaker-popover.js',
    'bootstrap-select-defaults.js',
    'activity-model.js',
    'activity.js',
    'configuration.js',
    'csv-export.js',
    'csv-import.js',
    'devices.js',
    'distro-model.js',
    'distro-picker.js',
    'distro-tags.js',
    'distro-details.js',
    'distro-tree-details.js',
    'distro-trees.js',
    'distros.js',
    'executed-tasks.js',
    'identity-model.js',
    'lab-model.js',
    'os-versions.js',
    'pool-create.js',
    'pools.js',
    'query-builder.js',
    'reserve-report.js',
    'reserve-workflow.js',
    'recipes.js',
    'installation-model.js',
    'task-library-model.js',
    'scheduler-model.js',
    'access-policy.js',
    'access-policy-model.js',
    'system-activity.js',
    'system-add.js',
    'system-access-policy.js',
    'system-commands.js',
    'system-exclude.js',
    'system-executed-tasks.js',
    'system-hardware.js',
    'system-install-options.js',
    'system-key-values.js',
    'system-lab-info.js',
    'system-list.js',
    'system-loan.js',
    'system-model.js',
    'system-notes.js',
    'system-owner.js',
    'system-pool.js',
    'system-power-settings.js',
    'system-provision.js',
    'system-quick-info.js',
    'system-rename.js',
    'system-report-problem.js',
    'system-scheduler-settings.js',
    'system-pool-access-policy.js',
    'system-pool-info.js',
    'system-pool-systems.js',
    'key-types.js',
    'power-types-model.js',
    'power-types.js',
    'retention-tags.js',
    'group-details.js',
    'group-members.js',
    'group-owners.js',
    'group-permissions.js',
    'group-rootpassword.js',
    'group-create.js',
    'groups.js',
    'labcontrollers.js',
    'comments-link.js',
    'ctrl-enter-form-submit.js',
    'job-actions.js',
    'job-header.js',
    'job-info.js',
    'job-matrix.js',
    'job-recipes.js',
    'jobs.js',
    'new-job.js',
    'recipe-progress.js',
    'users.js',
    'watchdogs.js',
    'prefs.js',
    'logs-link.js',
    'recipe-page.js',
    'recipe-header.js',
    'recipe-info.js',
    'recipe-installation.js',
    'recipe-tasks.js',
    'recipe-reservation.js',
    'reservation-duration-selection.js',
    'task-upload.js',
    'tasks.js',
]

STATIC_FILES = [
    'font-awesome/fonts/fontawesome-webfont.eot',
    'font-awesome/fonts/fontawesome-webfont.svg',
    'font-awesome/fonts/fontawesome-webfont.ttf',
    'font-awesome/fonts/fontawesome-webfont.woff',
    'font-awesome/fonts/fontawesome-webfont.woff2',
    'favicon.ico',
    'favicon-16.png',
    'favicon-32.png',
    'favicon-64.png',
    'favicon-152.png',
]

_lock = threading.Lock()
_urls = None
_stamp = None


def _find(source_dir, patterns):
    paths = []
    for pattern in patterns:
        matches = sorted(glob.glob(os.path.join(source_dir, pattern)))
        paths.extend(os.path.relpath(path, source_dir) for path in matches)
    return paths


def _read(source_dir, path):
    with io.open(os.path.join(source_dir, path), encoding='utf8') as f:
        return f.read()


def _run(command):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output, errors = process.communicate()
    if process.returncode != 0:
        raise RuntimeError('%s failed: %s' % (' '.join(command), errors.decode('utf8', 'replace')))
    return output.decode('utf8'), errors.decode('utf8', 'replace')


def _run_on_text(command, text, options=()):
    with tempfile.NamedTemporaryFile(prefix='beaker-assets-') as f:
        f.write(text.encode('utf8'))
        f.flush()
        return _run([command, f.name] + list(options))[0]


def compile_less(path):
    if six.PY2:
        return _run(['lessc', path])[0]
    css, errors = _run(['lesscpy', path])
    if errors:
        raise RuntimeError('lesscpy failed on %s: %s' % (path, errors))
    return css


def minify_css(css):
    if six.PY2:
        return _run_on_text('cssmin', css)
    import rcssmin
    return rcssmin.cssmin(css)


def minify_js(js):
    return _run_on_text('uglifyjs', js, ['--mangle'])


def rewrite_css_urls(css, directory):
    """Return the CSS with its relative URLs changed to work from the generated directory."""
    def rewrite(match):
        quote, url = match.groups()
        return 'url(%s%s%s)' % (quote, posixpath.normpath(posixpath.join('..', directory, url)), quote)
    return re.sub(r"""url\((["']?)(?!["']|data:|https?:|/|#)([^)"']+)\1\)""", rewrite, css)


def wrap_templates(templates):
    """Return JavaScript which defines the given (name, text) pairs as Underscore templates."""
    lines = [u'window.JST = window.JST || {};']
    for name, text in templates:
        lines.append(u'window.JST[%s] = _.template(%s);' % (json.dumps(name), json.dumps(text)))
    return u'\n'.join(lines) + u'\n'


def _get_library_css(source_dir):
    return u'\n'.join(rewrite_css_urls(_read(source_dir, path), posixpath.dirname(path))
                      for path in CSS_LIBRARIES)


def _get_style_css(source_dir):
    return rewrite_css_urls(compile_less(os.path.join(source_dir, 'style.less')), '')


def _get_templates_js(source_dir):
    return wrap_templates((os.path.splitext(os.path.relpath(path, 'jst'))[0], _read(source_dir, path))
                          for path in _find(source_dir, TEMPLATES))


def _get_css(source_dir):
    return minify_css(_get_library_css(source_dir) + u'\n' + _get_style_css(source_dir))


def _get_js(source_dir):
    parts = [_read(source_dir, path) for path in JS_LIBRARIES]
    parts.append(_get_templates_js(source_dir))
    parts.extend(_read(source_dir, path) for path in JS_FILES)
    return minify_js(u'\n'.join(parts))


def _generate(name, extension, sources, build):
    source_dir = os.path.abspath(config.get('basepath.assets'))
    output_dir = os.path.abspath(config.get('basepath.assets_cache'))
    version = hashlib.sha1(__version__.encode('utf8'))
    for path in sources:
        version.update(path.encode('utf8'))
        version.update(_read(source_dir, path).encode('utf8'))
    filename = '%s-%s.%s' % (name, version.hexdigest()[:8], extension)
    if not os.path.exists(os.path.join(output_dir, filename)):
        content = build(source_dir)
        if not os.path.isdir(output_dir):
            os.makedirs(output_dir)
        with tempfile.NamedTemporaryFile(dir=output_dir, delete=False) as f:
            f.write(content.encode('utf8'))
        os.chmod(f.name, 0o644)
        os.rename(f.name, os.path.join(output_dir, filename))
    return '/assets/generated/' + filename


def _build_urls():
    source_dir = os.path.abspath(config.get('basepath.assets'))
    less = _find(source_dir, LESS_SOURCES)
    templates = _find(source_dir, TEMPLATES)
    if config.get('assets.debug'):
        return {
            'css': ['/assets/' + path for path in CSS_LIBRARIES]
                   + [_generate('beaker-style', 'css', less, _get_style_css)],
            'js': ['/assets/' + path for path in JS_LIBRARIES]
                  + [_generate('beaker-jst', 'js', templates, _get_templates_js)]
                  + ['/assets/' + path for path in JS_FILES],
        }
    return {
        'css': [_generate('beaker', 'css', CSS_LIBRARIES + less, _get_css)],
        'js': [_generate('beaker', 'js', JS_LIBRARIES + templates + JS_FILES, _get_js)],
    }


def _get_stamp():
    source_dir = os.path.abspath(config.get('basepath.assets'))
    paths = _find(source_dir, CSS_LIBRARIES + LESS_SOURCES + JS_LIBRARIES + TEMPLATES + JS_FILES)
    stats = [os.stat(os.path.join(source_dir, path)) for path in paths]
    return [(path, stat.st_mtime, stat.st_size) for path, stat in zip(paths, stats)]


def get_asset_urls():
    """Return the URLs of the CSS and JavaScript files, building them first if needed.

    They are built once per process, or whenever a source file has changed if
    assets.auto_build is set.
    """
    global _urls, _stamp
    stamp = _get_stamp() if config.get('assets.auto_build') else None
    with _lock:
        if _urls is None or stamp != _stamp:
            _urls = _build_urls()
            _stamp = stamp
        return _urls


def list_asset_sources(source_dir):
    """Return the paths of all asset source files, relative to the given directory."""
    less = _find(source_dir, LESS_SOURCES)
    templates = _find(source_dir, TEMPLATES)
    return CSS_LIBRARIES + less + JS_LIBRARIES + templates + JS_FILES + STATIC_FILES
