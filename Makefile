PY ?= python3
PREFIX ?= $(HOME)/.local

.PHONY: help install doctor devices configure run test cover lint app-install app-uninstall udev release-prep
help:
	@echo "make install       install Direwolf, Pat and VardeFM (CLI; the app's Install buttons do the same)"
	@echo "make doctor        report what is installed and what is missing"
	@echo "make devices       list sound cards, PTT devices and serial ports"
	@echo "make configure     write Direwolf, Mercury and Pat configs from the saved settings"
	@echo "make run           open the app from this checkout"
	@echo "make app-install   put a launcher and the command in $(PREFIX) (needs pipx or pip --user)"
	@echo "make test          pytest"
	@echo "make cover         pytest, failing under 80% coverage"
	@echo "make lint          shellcheck + ruff (if installed) + compile check"

install:   ; $(PY) -m linux_modem_control install
doctor:    ; $(PY) -m linux_modem_control doctor
devices:   ; $(PY) -m linux_modem_control devices
configure: ; $(PY) -m linux_modem_control configure
run:       ; $(PY) -m linux_modem_control gui

test:      ; $(PY) -m pytest -q
cover:     ; $(PY) -m pytest -q --cov --cov-report=term-missing

lint:
	@if command -v shellcheck >/dev/null; then shellcheck -x -S warning scripts/*.sh; else echo "shellcheck not installed: skipped"; fi
	@if command -v ruff >/dev/null; then ruff check linux_modem_control tests; else echo "ruff not installed: skipped"; fi
	$(PY) -m compileall -q linux_modem_control

app-install:
	$(PY) -m pip install --user .
	install -Dm644 packaging/linux-modem-control.desktop $(PREFIX)/share/applications/linux-modem-control.desktop
	install -Dm644 packaging/linux-modem-control.png $(PREFIX)/share/icons/hicolor/512x512/apps/linux-modem-control.png
	-update-desktop-database $(PREFIX)/share/applications 2>/dev/null

app-uninstall:
	$(PY) -m pip uninstall -y linux-modem-control
	rm -f $(PREFIX)/share/applications/linux-modem-control.desktop $(PREFIX)/share/icons/hicolor/512x512/apps/linux-modem-control.png

udev:
	sudo install -m644 packaging/99-linux-modem-control.rules /etc/udev/rules.d/
	sudo udevadm control --reload
	sudo udevadm trigger --subsystem-match=hidraw
	@echo "Unplug and replug the interface, then restart the modem."

release-prep:
	scripts/prepare-release.sh $(VERSION)
