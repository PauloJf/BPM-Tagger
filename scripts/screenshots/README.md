# README screenshots

One command regenerates everything in [`docs/screenshots/`](../../docs/screenshots). It needs Docker and a built UI:

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
pwsh scripts/screenshots/capture.ps1
```

Give names to retake only some: `pwsh scripts/screenshots/capture.ps1 run home-mobile`.

- `demo_library.py` invents the library: artists, songs, covers, synthesised audio at each song's tempo, then ratings, plays,
  runs, playlists and accounts. Nothing in it is real, so nothing in the images is either.
- `capture.py` runs the app on that library and drives it with Playwright. Add a shot with one `s.take(...)` line.
- `Dockerfile` and `capture.ps1` put both in a throwaway container. The repository is mounted read-only; only the images come out.

The passwords in the scripts only ever exist inside that container.
