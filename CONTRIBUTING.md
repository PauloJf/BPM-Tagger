# Contributing to BPM Tagger

Thanks for helping out. BPM Tagger is maintained by one person, so small, focused changes get reviewed soonest.

## What fits

**Send a PR directly** for:

- bug fixes, ideally with a test that fails without the fix
- BPM detection accuracy, with before and after results on real tracks
- platform and packaging support, such as other CPU architectures
- documentation fixes

**Open an issue first** for new features, UI changes, new dependencies and large refactors. Run mode, Listen, playlists and libraries are still changing, and an issue saves you from building something that won't be merged.

**Out of scope:** downloading music, or code for music download providers. Please don't submit it.

For security problems, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## Set up

You need Python 3.12, Node.js 22 and ffmpeg. Without ffmpeg, the AAC/`.m4a` tests are skipped.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install ruff pytest
pip install --pre essentia       # optional second detector

cd frontend
npm ci
npm run build                    # Flask serves frontend/dist
cd ..
```

Use a **copy** of a few tracks for testing: the app writes tags to the files in `MUSIC_DIR`.

```bash
ENABLE_UI=true UI_PASSWORD=changeme MODE=watch \
  MUSIC_DIR=/path/to/test-music DB_PATH=./data/bpm.db python -m bpm_tagger
```

On Windows, run `.\run.ps1 -MusicDir "D:\test-music"` instead.

The app is then at <http://localhost:5000>. For frontend work, leave it running, start `npm run dev` in `frontend/` and open <http://localhost:5173>.

## Before you open a PR

```bash
ruff check bpm_tagger/ tests/
pytest -q

cd frontend
npm run typecheck
npm test
npm run build
```

CI runs the same checks, plus the core tests with only `requirements-core.txt` installed.

## Project rules

- **The core stands alone.** The core is BPM detection, tag writing, scanning and the database. It must never import an optional layer (`web/`, `integrations/`, `notify/`) at module level. `tests/test_core_isolation.py` enforces this. Mark new core tests with `pytestmark = pytest.mark.core`.
- **New features are opt-in.** They stay off, or do nothing, until someone configures them.
- **Database migrations only add.** Existing databases must keep working after an upgrade.
- **Routes are closed by default.** New endpoints are admin-only unless there is a reason to allow other roles, and anything that changes state needs the CSRF token.
- **Docs move with behaviour.** If users will notice the change, update `README.md`, and `DOCKERHUB_README.md` where it covers the same thing.
- **Leave `VERSION` alone.** Changing it on `main` publishes a release, so the maintainer does that along with the changelog.

[docs/referencia.md](docs/referencia.md) describes the architecture in more detail, and [DESIGN-SYSTEM.md](DESIGN-SYSTEM.md) covers the UI.

## Pull requests

- Branch from `main` and keep each PR to one change.
- Say what changed, why, and how you tested it. Add screenshots for UI changes.
- AI-assisted code is fine, as long as you understand it, have tested it and can answer questions about it.

## License and sign-off

BPM Tagger is licensed under [AGPL-3.0-or-later](LICENSE). You keep the copyright on your contribution and license it under the same terms.

Sign off each commit to certify the [Developer Certificate of Origin](https://developercertificate.org/), which says you have the right to submit the work:

```bash
git commit -s -m "Fix the thing"
```

This adds a `Signed-off-by` line with your Git name and email, which will be public. GitHub's `noreply` address is fine.
