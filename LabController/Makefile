
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

UNIT_DIR := $(shell pkg-config --variable systemdsystemunitdir systemd || echo /usr/lib/systemd/system)
TMPFILES_DIR := $(shell pkg-config --variable tmpfilesdir systemd || echo /usr/lib/tmpfiles.d)

.PHONY: build
build:
	rm -rf build
	python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir --wheel-dir build .

.PHONY: install
install: build
	python3 -m pip install --no-deps --no-index --no-warn-script-location --ignore-installed \
	    --root $(DESTDIR) --prefix /usr --find-links build beaker-lab-controller
	install -m0755 -d $(DESTDIR)/etc/beaker/power-scripts \
	    $(DESTDIR)/etc/beaker/install-failure-patterns \
	    $(DESTDIR)/var/www/beaker/logs \
	    $(DESTDIR)/run/beaker-lab-controller
	install -m0644 labcontroller.conf $(DESTDIR)/etc/beaker
	install -m0755 -d $(DESTDIR)/etc/cron.hourly
	install -m0755 cron.hourly/beaker_expire_distros $(DESTDIR)/etc/cron.hourly
	install -m0755 -d $(DESTDIR)/etc/sudoers.d
	install -m0644 sudoers.d/beaker_proxy_clear_netboot $(DESTDIR)/etc/sudoers.d
	install -m0755 -d $(DESTDIR)/etc/httpd/conf.d
	install -m0644 apache/beaker-lab-controller.conf $(DESTDIR)/etc/httpd/conf.d
	install -m0755 -d $(DESTDIR)/etc/rsyslog.d
	install -m0644 rsyslog.d/beaker-lab-controller.conf $(DESTDIR)/etc/rsyslog.d
	install -m0755 -d $(DESTDIR)/var/lib/beaker/addDistro.d
	install -m0755 addDistro/addDistro.sh $(DESTDIR)/var/lib/beaker
	install -m0755 addDistro/addDistro.d/* $(DESTDIR)/var/lib/beaker/addDistro.d
	install -m0755 -d $(DESTDIR)/usr/share/bkr/lab-controller
	install -m0644 apache/404.html aux/* $(DESTDIR)/usr/share/bkr/lab-controller
	install -m0755 -d $(DESTDIR)$(UNIT_DIR)
	install -m0644 systemd/*.service $(DESTDIR)$(UNIT_DIR)
	install -m0755 -d $(DESTDIR)$(TMPFILES_DIR)
	install -m0644 tmpfiles.d/beaker-lab-controller.conf $(DESTDIR)$(TMPFILES_DIR)

.PHONY: clean
clean:
	rm -rf build

.PHONY: check
check:
	env PYTHONPATH=src:../Common$${PYTHONPATH:+:$$PYTHONPATH} python3 -m pytest

.PHONY: devel
devel:
	DESTDIR="/" make install
