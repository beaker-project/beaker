# License: GPL v2 or later
# Copyright Red Hat Inc. 2008

UNIT_DIR := $(shell pkg-config --variable systemdsystemunitdir systemd || echo /usr/lib/systemd/system)
TMPFILES_DIR := $(shell pkg-config --variable tmpfilesdir systemd || echo /usr/lib/tmpfiles.d)

.PHONY: build
build:
	rm -rf build
	python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir --wheel-dir build .

.PHONY: install
install: build
	python3 -m pip install --no-deps --no-index --no-warn-script-location --ignore-installed \
	    --root $(DESTDIR) --prefix /usr --find-links build beaker-server
	install -m0755 -d $(DESTDIR)/etc/beaker \
	    $(DESTDIR)/run/beaker \
	    $(DESTDIR)/var/log/beaker \
	    $(DESTDIR)/var/cache/beaker/assets \
	    $(DESTDIR)/var/lib/beaker \
	    $(DESTDIR)/var/www/beaker/logs \
	    $(DESTDIR)/var/www/beaker/rpms \
	    $(DESTDIR)/var/www/beaker/repos \
	    $(DESTDIR)/usr/share/bkr/server/assets
	install -m0644 server.cfg $(DESTDIR)/etc/beaker
	install -m0755 -d $(DESTDIR)/etc/httpd/conf.d
	install -m0644 apache/beaker-server.conf $(DESTDIR)/etc/httpd/conf.d
	install -m0755 -d $(DESTDIR)/etc/cron.d
	install -m0644 cron.d/beaker $(DESTDIR)/etc/cron.d
	install -m0755 -d $(DESTDIR)/etc/rsyslog.d
	install -m0644 rsyslog.d/beaker-server.conf $(DESTDIR)/etc/rsyslog.d
	install -m0755 -d $(DESTDIR)/etc/logrotate.d
	install -m0644 logrotate.d/beaker $(DESTDIR)/etc/logrotate.d
	install -m0644 apache/*.wsgi $(DESTDIR)/usr/share/bkr
	cp -r bkr/server/static $(DESTDIR)/usr/share/bkr/server
	cd assets && env PYTHONPATH=..:../../Common$${PYTHONPATH:+:$$PYTHONPATH} \
	    python3 -c 'from bkr.server import assets; print("\n".join(assets.list_asset_sources(".")))' \
	    | xargs -I{} install -D -m0644 {} $(DESTDIR)/usr/share/bkr/server/assets/{}
	install -m0755 -d $(DESTDIR)$(UNIT_DIR)
	install -m0644 systemd/beakerd.service $(DESTDIR)$(UNIT_DIR)
	install -m0755 -d $(DESTDIR)$(TMPFILES_DIR)
	install -m0644 tmpfiles.d/beaker-server.conf $(DESTDIR)$(TMPFILES_DIR)

.PHONY: clean
clean:
	rm -rf build

.PHONY: check
check:
	env BEAKER_CONFIG_FILE=bkr/server/tests/unit-test.cfg \
	    PYTHONPATH=../Server:../Common$${PYTHONPATH:+:$$PYTHONPATH} python3 -m pytest --pyargs -v bkr.server.tests

.PHONY: devel
devel:
	-systemctl stop beakerd
	DESTDIR="/" make install
	systemctl daemon-reload
	systemctl restart beakerd

assets/favicon.ico: assets/favicon-16.png assets/favicon-32.png assets/favicon-64.png
	icotool -c -o $@ $^

assets/favicon-%.png: assets/favicon.svg
	inkscape -z -e $@ -w $* -h $* $<
	optipng $@
