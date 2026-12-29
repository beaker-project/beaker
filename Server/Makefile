# License: GPL v2 or later
# Copyright Red Hat Inc. 2008

BKR_PY3 ?= 0
COMMAND := python2

ifeq ($(BKR_PY3),1)
	COMMAND := python3
endif

.PHONY: build
build:
	env PYTHONPATH=../Common$${PYTHONPATH:+:$$PYTHONPATH} \
	    $(COMMAND) setup.py build --install-data=/usr/share/

.PHONY: install
install: build
	$(COMMAND) setup.py install -O1 --skip-build \
            --install-data=/usr/share --root $(DESTDIR)

.PHONY: clean
clean:
	$(COMMAND) setup.py clean
	rm -rf build

.PHONY: check
check:
	./run-tests.sh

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
