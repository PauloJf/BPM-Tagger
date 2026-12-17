"""Build the made-up library the README screenshots show.

Everything here is invented: artists, albums, songs, cover art, and the audio
itself (a drum loop synthesised at each song's tempo), so the images carry
nobody's copyright and nobody's real library. The database is then seeded with
the things a library gathers over time: detector results, ratings, plays, runs,
playlists and accounts. Deterministic: same seed, same screenshots.

    python scripts/screenshots/demo_library.py <output dir>

writes <output dir>/music and <output dir>/data/bpm.db. capture.ps1 runs it for
you in a throwaway container.
"""
import io
import json
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import soundfile as sf
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TBPM, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, USLT
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from werkzeug.security import generate_password_hash  # noqa: E402

from bpm_tagger.bpm.tags import get_file_hash  # noqa: E402
from bpm_tagger.db import BPMDatabase  # noqa: E402
from bpm_tagger.db import runs as runs_module  # noqa: E402

SR = 22050
rng = random.Random(20)

# artist, album, year, genre, format, tempo range, cover style, songs
ALBUMS = [
    ("Velvet Meridian", "Night Bus North", 2021, "Synthwave", "flac", (78, 88), "sun",
     ["Last Stop Lights", "Copper Skyline", "Northbound", "Radio Static", "Window Seat", "Terminal 4", "Afterglow Avenue"]),
    ("Velvet Meridian", "Parallel Summers", 2024, "Synthwave", "flac", (112, 124), "sun",
     ["Parallel Summers", "Cassette Coast", "Pale Neon", "Slow Pier", "Heatwave Hotel", "Goodbye, Arcade"]),
    ("Kite Season", "Small Weather", 2019, "Indie Pop", "mp3", (148, 162), "hills",
     ["Small Weather", "Paper Boats", "Borrowed Bicycle", "Tell the Harbour", "Orchard Street", "Loose Change", "Kitchen Radio"]),
    ("Kite Season", "The Long Way Home", 2023, "Indie Pop", "flac", (158, 172), "hills",
     ["The Long Way Home", "Seven Bridges", "Run With the Tide", "Marigold", "Half a Map", "Wide Awake"]),
    ("Oslo Transit", "Interchange", 2020, "Techno", "flac", (126, 134), "lines",
     ["Interchange", "Platform 9", "Ring Line", "Signal Failure", "Night Service", "Depot"]),
    ("Oslo Transit", "Express", 2025, "Techno", "flac", (136, 144), "lines",
     ["Express", "Third Rail", "Overground", "Doors Closing", "Return Ticket"]),
    ("Maré Alta", "Sal e Vento", 2022, "Bossa Nova", "mp3", (72, 84), "waves",
     ["Sal e Vento", "Farol", "Rua da Praia", "Janela Azul", "Domingo Lento", "Maresia"]),
    ("Hollow Pines", "Field Recordings", 2018, "Folk", "flac", (84, 98), "trees",
     ["Cedar", "First Frost", "The Ferryman", "Lantern", "Riverbed", "Old Maps", "Wintering"]),
    ("Juno Arcade", "Press Start", 2023, "Electro Pop", "mp3", (164, 178), "dots",
     ["Press Start", "Extra Life", "High Score", "Pixel Heart", "Bonus Stage", "Player Two", "Continue?"]),
    ("Juno Arcade", "Neon Sprint", 2025, "Electro Pop", "flac", (172, 184), "dots",
     ["Neon Sprint", "Finish Line", "Double Jump", "Speedrun", "Cool Down"]),
    ("Tin Lantern", "Workshop Songs", 2017, "Rock", "mp3", (140, 156), "blocks",
     ["Hammer and Thread", "Bright Machinery", "Sawdust", "Blueprint", "Copper Wire", "Closing Time"]),
    ("Saffron Choir", "Daybreak", 2024, "Soul", "flac", (92, 106), "sun",
     ["Daybreak", "Honey Light", "Carry Me Over", "Sunday Shoes", "Golden Hour Blues", "Amen, Anyway"]),
    ("Deep Field", "Redshift", 2021, "Drum & Bass", "flac", (170, 176), "rings",
     ["Redshift", "Event Horizon", "Dark Matter", "Escape Velocity", "Parallax", "Cosmic Web", "Low Orbit"]),
    ("Deep Field", "Blue Shift", 2025, "Drum & Bass", "flac", (172, 176), "rings",
     ["Blue Shift", "Perihelion", "Gravity Assist", "Aurora Line", "Touchdown"]),
    ("Paloma Grey", "Letters Unsent", 2022, "Singer-Songwriter", "mp3", (68, 82), "waves",
     ["Letters Unsent", "Ink", "Blue Envelope", "Postscript", "Return to Sender"]),
    ("Concrete Garden", "Rooftops", 2020, "Hip-Hop", "mp3", (82, 94), "blocks",
     ["Rooftops", "Corner Store", "Streetlight Sermon", "Fire Escape", "City Bloom", "Elevator Talk"]),
    ("Cold Harbour", "Breakwater", 2019, "Post-Punk", "flac", (150, 168), "lines",
     ["Breakwater", "Undertow", "Grey Ferry", "Salt Lamp", "Storm Glass", "Anchor"]),
    ("Mira Solé", "Disco Lunar", 2024, "Disco", "flac", (116, 126), "rings",
     ["Disco Lunar", "Mirrorball", "Satellite Love", "Midnight Orbit", "Silver Shoes", "One More Moon"]),
]

LYRICS = [
    "Streetlight counting every step I make", "Cold air waking up the morning",
    "I took the long way, the long way home", "Seven bridges and a song I know",
    "Keep the rhythm, let the river lead", "All the windows turning gold",
    "I took the long way, the long way home", "And every mile is a little less alone",
    "Run it slow and run it true", "Nothing left that I need to prove",
    "I took the long way, the long way home", "I took the long way back to you",
]


def cover(style: str, hue: float, seed: int, size: int = 640) -> bytes:
    """A flat, poster-like cover. `hue` 0..1."""
    r = random.Random(seed)

    def col(dh, s, v):
        return Image.new("HSV", (1, 1), (int(((hue + dh) % 1) * 255), int(s * 255), int(v * 255))).convert("RGB").getpixel((0, 0))

    top, bottom = np.array(col(0, .72, .34), float), np.array(col(.09, .68, .88), float)
    ramp = np.linspace(0, 1, size)[:, None, None] ** 1.2
    im = Image.fromarray(np.broadcast_to(top * (1 - ramp) + bottom * ramp, (size, size, 3)).astype("uint8"))
    d = ImageDraw.Draw(im)
    dark, light, pop = col(-.03, .8, .16), col(.12, .25, .98), col(.45, .62, .95)
    c = size / 2
    if style == "sun":
        d.ellipse([c - 170, c - 190, c + 170, c + 150], fill=light)
        for i in range(7):
            y = c - 10 + i * 24
            d.rectangle([0, y, size, y + 4 + i * 2.4], fill=tuple(int(v) for v in top * (1 - y / size) + bottom * (y / size)))
        d.rectangle([0, size * .78, size, size], fill=dark)
    elif style == "hills":
        d.ellipse([size * .62, 80, size * .62 + 130, 210], fill=light)
        for k in range(4):
            base, amp, ph = size * (.45 + k * .13), 60 - k * 8, r.random() * 6
            pts = [(x, base + amp * math.sin(x / (95 + 30 * k) + ph)) for x in range(0, size + 8, 8)]
            d.polygon(pts + [(size, size), (0, size)], fill=col(.03 * k, .7, .62 - k * .14))
    elif style == "lines":
        for k in range(9):
            x = -size * .4 + k * 130
            d.line([(x, size), (x + size * .75, 0)], fill=[light, pop, dark][k % 3], width=[8, 26, 46][k % 3])
    elif style == "waves":
        for k in range(8):
            ph = k * .7 + r.random()
            pts = [(x, 170 + k * 62 + 22 * math.sin(x / 62 + ph)) for x in range(0, size + 6, 6)]
            d.line(pts, fill=light if k % 3 else pop, width=12)
    elif style == "trees":
        d.ellipse([c - 120, 90, c + 120, 330], fill=light)
        for k in range(9):
            x, h = 10 + k * 78, r.randint(200, 400)
            d.polygon([(x - 62, size), (x + 62, size), (x, size - h)], fill=dark if k % 2 else col(.02, .7, .3))
    elif style == "dots":
        for i in range(8):
            for j in range(8):
                rad = 8 + 24 * abs(math.sin(i * .6 + j * .45 + seed))
                d.ellipse([i * 80 + 40 - rad, j * 80 + 40 - rad, i * 80 + 40 + rad, j * 80 + 40 + rad], fill=pop if (i + j + seed) % 5 == 0 else light)
    elif style == "blocks":
        for i in range(8):
            h = r.randint(140, 470)
            d.rectangle([i * 80, size - h, i * 80 + 76, size], fill=[dark, pop, light][r.choice([0, 0, 1, 2])])
    elif style == "rings":
        for k in range(7, 0, -1):
            rad = k * 42
            d.ellipse([c - rad, c - rad, c + rad, c + rad], fill=[dark, col(.05, .7, .6), light, pop][k % 4])
    im = im.filter(ImageFilter.GaussianBlur(.6))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


def song(bpm: float, seconds: int, seed: int) -> tuple[np.ndarray, list[float]]:
    """A drum-and-bass-note loop with an intro, breakdown and outro; returns the
    samples and 300 waveform bars."""
    r = np.random.default_rng(seed)
    beat = int(SR * 60 / bpm)
    t = np.arange(beat * 4) / SR
    bar = np.zeros(beat * 4, "float32")
    root = [55.0, 61.7, 65.4, 73.4][seed % 4]
    for b in range(4):
        n = np.arange(min(beat, SR // 4)) / SR
        kick = np.sin(2 * np.pi * (48 * n + 14 * (1 - np.exp(-n * 30)))) * np.exp(-n * 13)
        bar[b * beat:b * beat + len(n)] += .75 * kick.astype("float32")
        h = np.arange(min(beat // 3, SR // 12)) / SR
        at = b * beat + beat // 2
        bar[at:at + len(h)] += (.16 * r.standard_normal(len(h)) * np.exp(-h * 60)).astype("float32")
    bar += (.12 * np.sign(np.sin(2 * np.pi * root * t)) * (np.sin(np.pi * bpm / 60 * t) ** 2)).astype("float32")
    y = np.tile(bar, math.ceil(seconds * SR / len(bar)))[:seconds * SR]
    x = np.linspace(0, 1, len(y))
    knots = [0, .04, .12, .3, .36, .5, .56, .64, .7, .9, .97, 1]
    level = [.05, .35, .6, .85, .55, .95, .35, .4, 1, .95, .4, .03]
    y = y * np.interp(x, knots, [v * float(r.uniform(.85, 1)) for v in level]).astype("float32")
    bars = np.interp(np.linspace(0, 1, 300), knots, level) * r.uniform(.62, 1, 300)
    return y * .8, [round(float(v), 4) for v in bars / bars.max()]


def write_file(path: Path, y, tags: dict, art: bytes, lrc: str | None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".flac":
        sf.write(path, y, SR, format="FLAC", subtype="PCM_16")
        f = FLAC(path)
        for k, v in tags.items():
            f[k] = str(v)
        if lrc:
            f["lyrics"] = lrc
        pic = Picture()
        pic.type, pic.mime, pic.data = 3, "image/jpeg", art
        f.add_picture(pic)
        f.save()
        return
    sf.write(path, y, SR, format="MP3")
    i = ID3()
    for frame, key in ((TIT2, "title"), (TPE1, "artist"), (TPE2, "albumartist"), (TALB, "album"),
                       (TRCK, "tracknumber"), (TDRC, "date"), (TCON, "genre"), (TBPM, "bpm")):
        i.add(frame(encoding=3, text=str(tags[key])))
    if lrc:
        i.add(USLT(encoding=3, lang="eng", desc="", text=lrc))
    i.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=art))
    i.save(path)


def build(out: Path):
    music, data = out / "music", out / "data"
    data.mkdir(parents=True, exist_ok=True)
    db = BPMDatabase(str(data / "bpm.db"))
    tracks, n = [], 0
    for a, (artist, album, year, genre, ext, (lo, hi), style, songs) in enumerate(ALBUMS):
        art = cover(style, (a * .618 + .62) % 1, a)
        for no, title in enumerate(songs, 1):
            n += 1
            bpm = round(rng.uniform(lo, hi), 1)
            secs = rng.randint(168, 292)
            y, bars = song(bpm, secs, n)
            lrc = None
            if title == "The Long Way Home" or rng.random() < .3:
                lrc = "\n".join(f"[{(8 + i * 9) // 60:02d}:{(8 + i * 9) % 60:02d}.00]{line}" for i, line in enumerate(LYRICS))
            path = music / artist / album / f"{no:02d} - {title.replace('?', '')}.{ext}"
            write_file(path, y, {"title": title, "artist": artist, "albumartist": artist, "album": album,
                                 "tracknumber": no, "date": year, "genre": genre, "bpm": round(bpm)}, art, lrc)
            # What a scan would have stored. A handful disagree, as real ones do.
            es, lb, final = bpm + rng.uniform(-.4, .4), bpm + rng.uniform(-1.6, 1.6), bpm
            conf, review = rng.uniform(.62, .97), False
            if n % 19 == 4:
                lb, conf, review = bpm * rng.choice([.75, 1.33, .67]), rng.uniform(.3, .5), True
            db.upsert_track(str(path), get_file_hash(str(path)), final, None, round(es, 1), round(lb, 1),
                            round(conf, 2), "essentia+librosa", "done", needs_review=review,
                            waveform_peaks=json.dumps({"peaks": bars, "duration": float(secs)}),
                            loudness_lufs=round(rng.uniform(-15, -7), 1), loudness_source="measured")
            if lrc:
                db.set_lyrics_state(str(path), "embedded", True)
            tracks.append({"path": str(path), "artist": artist, "album": album, "title": title, "bpm": bpm, "ms": secs * 1000})
    for t in rng.sample(tracks, 6):
        db.lock_track(t["path"], t["bpm"])
    # A library grows over months; the Library page lists the newest first.
    with db._connect() as conn:
        for t in tracks:
            seen = datetime.now(timezone.utc) - timedelta(hours=rng.uniform(5, 4000))
            conn.execute("UPDATE tracks SET analyzed_at = ? WHERE file_path = ?", (seen.isoformat(), t["path"]))
        conn.commit()

    # The same tag pass a scan does, so titles and artists are there for the rest.
    from bpm_tagger.config import build_config
    from bpm_tagger.scan.scanner import BPMTagger
    cfg = build_config()
    cfg["db_path"], cfg["music_dir"] = str(data / "bpm.db"), str(music)
    BPMTagger(cfg).index_tags()

    def pick(*artists):
        return [t for t in tracks if t["artist"] in artists]

    def folds(t, target, pct=.08):
        return min(abs(target - t["bpm"] * m) / (t["bpm"] * m) for m in (.5, 1, 2)) <= pct

    lists = [
        ("Morning 10K", "Easy start, quick finish.", True, rng.sample(pick("Kite Season", "Juno Arcade", "Deep Field"), 28)),
        ("Easy Sunday", "Conversation pace.", False, [t for t in tracks if folds(t, 155, .05)][:22]),
        ("Intervals", "Short and loud.", False, pick("Deep Field", "Juno Arcade", "Cold Harbour")[1::2]),
        ("Dinner at Ours", "No running involved.", False, pick("Maré Alta", "Saffron Choir", "Paloma Grey", "Hollow Pines")[::2]),
        ("Night Drive", "", False, pick("Velvet Meridian", "Oslo Transit", "Mira Solé")[::2]),
        ("New in 2025", "", False, [t for t in tracks if t["album"] in ("Express", "Neon Sprint", "Blue Shift")]),
    ]
    ids = {}
    for name, desc, pinned, items in lists:
        items = items[:]
        rng.shuffle(items)
        ids[name] = db.add_local_playlist(name)
        db.add_tracks_to_local_playlist(ids[name], [t["path"] for t in items])
        db.update_playlist_meta(ids[name], description=desc, pinned=pinned)

    pw = generate_password_hash("runmode123")
    sam = db.add_player("sam", pw, playlist_ids=[ids["Morning 10K"], ids["Easy Sunday"]])
    db.add_player("ana", pw, role="member", full_access=True)

    weights = [0, 1, 2, 5, 9, 6]
    for t in tracks:
        if rng.random() < .62:
            db.set_rating("admin", t["path"], rng.choices([None, 1, 2, 3, 4, 5], weights)[0])
        if rng.random() < .3:
            db.set_rating(f"player:{sam}", t["path"], rng.choice([3, 4, 4, 5]))

    star = next(t for t in tracks if t["title"] == "The Long Way Home")  # the track page shot
    db.set_rating("admin", star["path"], 5)

    # Ten weeks of runs, about three a week, through the app's own recording path.
    now = datetime.now(timezone.utc).replace(minute=12, second=0, microsecond=0)
    real_now = runs_module._now
    favourites = {t["path"]: rng.random() ** 3 for t in tracks} | {star["path"]: .9}
    presets = [(155, "library"), (165, "library"), (165, f"playlist:{ids['Morning 10K']}"), (175, f"playlist:{ids['Intervals']}"),
               (155, f"playlist:{ids['Easy Sunday']}")]
    for back in range(70, 0, -1):
        day = now - timedelta(days=back)
        if day.weekday() not in (1, 3, 6) and back != 1:
            continue
        target, source = rng.choice(presets)
        owner = f"player:{sam}" if rng.random() < .25 else "admin"
        if owner != "admin":
            source = f"playlist:{ids['Morning 10K']}"
        at = day.replace(hour=rng.choice([6, 7, 18]))
        run = {"source": source, "target": target}
        pool = [t for t in tracks if folds(t, target)]
        chosen = sorted(pool, key=lambda t: -favourites[t["path"]] * rng.random())[:rng.randint(8, 15)]
        for t in chosen:
            mult = min((.5, 1, 2), key=lambda m: abs(target - t["bpm"] * m))
            rate = target / (t["bpm"] * mult)
            wall = t["ms"] / rate
            at += timedelta(milliseconds=wall)
            runs_module._now = lambda at=at: at
            shifted = abs(rate - 1) > .005
            db.record_play_event(owner, t["path"], duration_ms=t["ms"], cadence=target, stretched=shifted, run=run)
            db.add_run_stats({"wall_ms": wall, "shifted_ms": wall if shifted else 0, "native_ms": t["ms"],
                              "cadence_weighted": target * wall, "tracks_played": 1,
                              f"cad_{target // 10 * 10}": wall}, owner=owner, run=run)
            db.bump_play_count(t["path"])
        db.close_run(owner)
    # And plain listening.
    for _ in range(420):
        t = rng.choices(tracks, [favourites[x["path"]] + .03 for x in tracks])[0]
        runs_module._now = lambda at=now - timedelta(hours=rng.randint(20, 1600)): at
        db.record_play_event("admin", t["path"], duration_ms=t["ms"])
        db.bump_play_count(t["path"])
    runs_module._now = real_now
    print(f"{len(tracks)} tracks, {len(ids)} playlists -> {out}")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
