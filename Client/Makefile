
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

COMPLETIONS_DIR := $(shell pkg-config --variable completionsdir bash-completion || echo /etc/bash_completion.d)

.PHONY: build
build:
	rm -rf build
	python3 -m pip wheel --no-deps --no-build-isolation --no-cache-dir --wheel-dir build .

.PHONY: install
install: build
	python3 -m pip install --no-deps --no-index --no-warn-script-location --ignore-installed \
	    --root $(DESTDIR) --prefix /usr --find-links build beaker-client
	install -m0755 -d $(DESTDIR)/etc/beaker $(DESTDIR)$(COMPLETIONS_DIR)
	install -m0644 bash-completion/bkr $(DESTDIR)$(COMPLETIONS_DIR)/bkr

.PHONY: clean
clean:
	rm -rf build

.PHONY: check
check:
	env PYTHONPATH=src:../Common$${PYTHONPATH:+:$$PYTHONPATH} python3 -m pytest

.PHONY: devel
devel:
	DESTDIR="/" make install
