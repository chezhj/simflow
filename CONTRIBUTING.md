# Contributing to SimFlow

Thanks for wanting to help. SimFlow is a hobby project run by one person, so
replies come when flying and work allow. Please read this before opening a pull
request; it saves both of us time.

## Say hello first

Before you write code, **introduce yourself in
[Discussions](https://github.com/chezhj/simflow/discussions) (or comment on an
existing issue)**: who you are, which part you want to work on, and how you
use SimFlow (sim, aircraft, how you fly). A couple of lines is plenty.

- Pull requests that arrive without a prior issue or introduction may be
  closed with a pointer back here, however good the code is.
- If an issue for your idea already exists, comment there that you are picking
  it up, so two people don't do the same work.
- Wait for a "go ahead" from the maintainer before you start anything large,
  or anything that touches the database, the checklist content or the plugin.

## Good first contributions

- Bug reports (use the issue form) with steps to reproduce, the aircraft and plugin version, and the
  relevant lines from `XPPython3Log.txt` (`[xFlow]` lines).
- Small fixes and clean-ups that stay inside one area.
- Corrections to checklist wording or auto-check rules, with the source you
  based them on.

## Working on a change

```bash
poetry install
poetry run python manage.py runserver
poetry run pytest
djlint checklist/templates/
```

`CLAUDE.md` is the fastest way into the architecture.

Things that need extra care, and are why a prior conversation helps:

- **Checklist content** lives in `checklist/fixtures/checklist_content.json`.
  A content change needs a `content_version` bump.
- **Migrations** run on the live database at deploy time. Keep them small and
  say so in the PR.
- **The X-Plane plugin** (`xplane_plugin/PI_xFlow/`): any change there needs
  `python scripts/make_plugin_depot.py` run in the same PR.
- Tests that touch SimBrief must mock `requests.get`; real network calls fail
  on purpose.

## Pull requests

- Branch from `master`, and open the PR against `master`.
- PRs are squash-merged, so **the PR title becomes the commit message**. Use
  [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>(<scope>): <subject>`, for example
  `fix(simbrief): convert lbs plan mass to kg`. Lowercase subject, imperative,
  no trailing full stop, at most 72 characters. Types: `feat`, `fix`,
  `refactor`, `perf`, `docs`, `chore`, `test`, `build`, `ci`, `style`.
- Link the issue (`Closes #123`), say what changed and how you checked it.
- Keep the PR to one thing. Unrelated clean-ups go in their own PR.
- The `test` and `pr-title` checks must be green. If a check fails because of
  your change, fix it; if you think it is a flaky or unrelated failure, say so.
- A first PR from a new contributor needs the maintainer to approve the CI run
  before checks start. That is normal.

## What the maintainer handles

Releases, version bumps, changelog entries, tags, deployment and the plugin
release are done by the maintainer only. Please don't edit `CHANGELOG.md` or
version numbers in a PR.

## Licence

By contributing you agree your work is released under the project's
[MIT licence](LICENSE).
