
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

.PHONY: build
build:
	rm -rf build
	python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir --wheel-dir build .

.PHONY: install
install: build
	python3 -m pip install --no-deps --no-index --no-warn-script-location --ignore-installed \
	    --root $(DESTDIR) --prefix /usr --find-links build beaker-integration-tests
	install -m0755 -d $(DESTDIR)/usr/share/beaker-integration-tests
	install -m0644 motd.xml $(DESTDIR)/usr/share/beaker-integration-tests

.PHONY: clean
clean:
	rm -rf build

.PHONY: check
check:
	# This package contains only integration tests, no unit tests.
