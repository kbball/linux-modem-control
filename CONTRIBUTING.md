# Contributing

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), never on `main`; open a pull request. The required checks are `Python`, `Shell` and `GUI`.
- `make test`, `make cover` (must stay above 80%) and `make lint` must pass before you open the PR. The GTK smoke test needs GTK 4, libadwaita and a display; without them it skips, and CI runs it under `xvfb-run`.
- Core logic goes in the GTK-free modules and is unit tested; `ui/` stays thin. Settings panels are data in `ui/specs.py`.
- Every user-visible change gets a `CHANGELOG.md` entry under Unreleased. `plan.md` lists only what remains.
- Anything that keys a transmitter needs an explicit, confirmed user action. Say in the PR what you tested on air or on a dummy load, and mark Linux behaviour you could not test as unverified.
- Bumping a program version: change `versions.env` and `linux_modem_control/installer.py` together (a test checks they agree), read the upstream release notes, and test with a real radio before merging.
- Release: `make release-prep VERSION=X.Y.Z`, merge, then push the tag `vX.Y.Z`.
