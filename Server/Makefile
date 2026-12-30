# License: GPL v2 or later
# Copyright Red Hat Inc. 2008

.PHONY: build
build:
	env PYTHONPATH=../Common$${PYTHONPATH:+:$$PYTHONPATH} \
	    python3 setup.py build --install-data=/usr/share/

.PHONY: install
install: build
	python3 setup.py install -O1 --skip-build \
            --install-data=/usr/share --root $(DESTDIR)

.PHONY: clean
clean:
	python3 setup.py clean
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
