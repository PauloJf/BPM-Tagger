"""Core tagger — scan phases, parallel processing, watch loop, and review report."""

import csv
import json
import logging
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from watchdog.observers import Observer

from .. import hooks
from ..bpm.loudness import analyze_loudness, shared_decode
from ..bpm.pipeline import ScanProgress, detect_bpm
from ..bpm.tags import get_file_hash, write_bpm_tag
from ..bpm.waveform import compute_waveform_peaks
from ..config import waveforms_enabled
from ..db import BPMDatabase
from .watcher import WatchHandler

if TYPE_CHECKING:
    from ..notify.ntfy import NotificationManager

log = logging.getLogger(__name__)


def _build_reasons(track: dict, conf_threshold: float, bpm_min: float, bpm_max: float) -> list[str]:
    reasons = []
    if track.get("needs_review"):
        reasons.append(f"detector disagreement (dr={track.get('bpm_dr')} es={track.get('bpm_es')} lb={track.get('bpm_lb')})")
    conf = track.get("bpm_confidence")
    if conf is not None and conf < conf_threshold:
        reasons.append(f"low confidence ({conf:.2f})")
    if track.get("detector") == "librosa":
        reasons.append("fallback detector only")
    bpm = track.get("bpm")
    if bpm is not None and (bpm < bpm_min or bpm > bpm_max):
        reasons.append(f"out of range ({bpm:.1f} BPM)")
    return reasons


class BPMTagger:
    def __init__(self, config: dict, progress: Optional[ScanProgress] = None):
        self.config = config
        self.progress = progress or ScanProgress()
        self.db = BPMDatabase(config["db_path"])
        self.db.ensure_main_folder(config["music_dir"])
        self.notifier: Optional["NotificationManager"] = None
        if config.get("ntfy_url") and config.get("ntfy_topic"):
            from ..notify.ntfy import NotificationManager
            self.notifier = NotificationManager(
                ntfy_url=config["ntfy_url"],
                topic=config["ntfy_topic"],
                batch_size=int(config.get("ntfy_batch_size", 10)),
                min_interval=int(config.get("ntfy_min_interval", 300)),
                notify_review=config.get("ntfy_notify_review", True),
            )
        self._pause_event = threading.Event()
        self._pause_event.set()   # set = running; clear = paused
        self._stop_event  = threading.Event()

    def process_file(self, file_path: str, force: bool = False) -> dict:
        """Analyze one file. Returns dict with 'status': tagged | skipped | error."""
        if Path(file_path).suffix.lower() not in self.config["extensions"]:
            return {"status": "skipped"}

        file_hash = get_file_hash(file_path)
        if not force and not self.db.needs_analysis(file_path, file_hash):
            log.debug("Skip (unchanged/locked): %s", Path(file_path).name)
            return {"status": "skipped"}

        log.info("Analyzing: %s", Path(file_path).name)
        self.progress.set_file(file_path)
        try:
            result = detect_bpm(file_path, self.config, self.progress)
            bpm = result["bpm"]
            review_flag = " [needs review]" if result["needs_review"] else ""
            log.info("  %.1f BPM (conf %.2f, %s)%s",
                     bpm, result["confidence"], result["detector"], review_flag)

            if self.config["write_tags"]:
                # write_bpm_tag returns False on a failed write (it logs the
                # reason itself). Ignoring it meant a file whose tag never
                # landed was still counted and reported as "tagged", so the
                # scan summary could claim work it hadn't done.
                if not write_bpm_tag(file_path, bpm, self.config.get("preserve_mtime", True)):
                    log.warning("BPM %.1f computed but the tag could not be written to %s",
                                bpm, Path(file_path).name)
                # Re-read hash after tagging so the stored value matches the
                # post-tag file state; otherwise the next scan sees a mismatch
                # and re-analyzes an already-tagged file.
                file_hash = get_file_hash(file_path)

            # Loudness, while the file is still warm in the OS page cache. An
            # existing ReplayGain tag short-circuits the decode entirely, so most
            # already-tagged libraries pay nothing here.
            audio = shared_decode(file_path)
            lufs = source = None
            if self.config.get("measure_loudness", True):
                lufs, source = analyze_loudness(file_path, audio=audio)

            # The waveform, only when something will show it (COMPUTE_WAVEFORMS;
            # auto = UI on), from the audio decoded above if it was.
            # Skipped rows stay NULL: the UI recomputes on demand, and the upsert's
            # COALESCE never wipes peaks a previous scan stored.
            waveform_peaks = None
            if waveforms_enabled(self.config):
                waveform_peaks = (compute_waveform_peaks(file_path, audio=audio) if audio.loaded
                                  else compute_waveform_peaks(file_path))
            del audio       # tens of MB per file; the rest doesn't need it

            # Empty when clean — never store the literal "[]" (see the "problems"
            # filter/count, which key off NULL rather than parsing empty arrays).
            decode_warnings = result.get("decode_warnings") or []
            warnings_json = json.dumps(decode_warnings) if decode_warnings else None

            self.db.upsert_track(
                file_path, file_hash,
                bpm, result["bpm_dr"], result["bpm_es"], result["bpm_lb"],
                result["confidence"], result["detector"],
                "done", needs_review=result["needs_review"],
                waveform_peaks=waveform_peaks,
                loudness_lufs=lufs, loudness_source=source,
                decode_warnings=warnings_json,
            )

            if self.notifier:
                self.notifier.add(file_path, bpm)
            self._fingerprint(file_path, file_hash)

            self.progress.finish_file(file_path, bpm)
            return {"status": "tagged", **result}
        except Exception as exc:
            log.error("Error analyzing %s: %s", file_path, exc)
            self.db.upsert_track(
                file_path, file_hash,
                None, None, None, None, None, None, "error", error=str(exc),
            )
            self.progress.finish_file(file_path, None)
            return {"status": "error"}

    def _process_files_parallel(self, file_paths: list[str], force: bool) -> dict:
        workers = int(self.config.get("workers", 1))
        counts = {"tagged": 0, "skipped": 0, "errors": 0, "needs_review": 0}
        paths = iter(file_paths)

        with ThreadPoolExecutor(max_workers=workers) as executor:
            in_flight: set = set()

            def fill():
                """Top the pool back up to `workers` in-flight tasks. Honours
                pause (blocks) and stop (submits nothing more)."""
                while len(in_flight) < workers:
                    if self._stop_event.is_set():
                        return
                    self._pause_event.wait()   # blocks here while paused
                    if self._stop_event.is_set():
                        return
                    fp = next(paths, None)
                    if fp is None:
                        return
                    in_flight.add(executor.submit(self.process_file, fp, force))

            fill()
            # Sliding window: as each file finishes, immediately submit the next
            # instead of waiting for a whole batch — the slowest file no longer
            # stalls the others.
            while in_flight:
                done, still = wait(in_flight, return_when=FIRST_COMPLETED)
                in_flight.difference_update(done)
                self._tally(done, counts)
                fill()
        return counts

    def _tally(self, futures, counts: dict) -> None:
        """Fold a set of completed futures into the running counts dict."""
        for future in futures:
            try:
                result = future.result()
            except Exception as exc:
                log.error("Worker exception: %s", exc)
                counts["errors"] += 1
                continue
            if result["status"] == "tagged":
                counts["tagged"] += 1
                if result.get("needs_review"):
                    counts["needs_review"] += 1
            elif result["status"] == "error":
                counts["errors"] += 1
            else:
                counts["skipped"] += 1

    def _finish_scan(self, counts: dict, label: str, full_rescan: bool = False):
        if self.notifier:
            self.notifier.flush()
            if counts["tagged"] or counts["needs_review"]:
                stats = self.db.get_stats()
                self.notifier.send_summary(stats["total"], counts["tagged"],
                                           counts["errors"], counts["needs_review"])
        hooks.library_changed(self.config, full=full_rescan)
        log.info("%s done — %d tagged (%d need review), %d skipped, %d errors",
                 label, counts["tagged"], counts["needs_review"],
                 counts["skipped"], counts["errors"])
        # Worker threads have exited; their thread-local model instances are eligible
        # for collection. Run GC explicitly to reclaim torch weights promptly.
        import gc; gc.collect()

    def _needs_analysis_fast(self, fp: str, tracked: dict) -> bool:
        """Check if a file needs analysis against bulk-loaded DB data."""
        rec = tracked.get(fp)
        if rec is None:
            return True
        file_hash, status, locked = rec
        if locked:
            return False
        if status != "done":
            return True
        return file_hash != get_file_hash(fp)

    def scan_directory(self, force: bool = False) -> dict:
        self._stop_event.clear()
        self._pause_event.set()
        self.progress.set_paused(False)

        # Phase 1 — discovery: register every audio file as 'pending' so the
        # full library is visible in the UI immediately, before analysis begins.
        # Every enabled folder is walked; an offline one (missing or empty root:
        # an unmounted drive) is skipped, and its tracks are left alone below.
        entries: list[tuple[str, str]] = []
        offline_roots: list[str] = []
        for folder in self.db.scan_roots(self.config["music_dir"]):
            if not folder["online"]:
                log.warning("Folder %s (%s) is missing or empty — skipped, its tracks are kept",
                            folder["name"], folder["path"])
                offline_roots.append(folder["path"])
                continue
            for root, _, files in os.walk(folder["path"]):
                for fname in sorted(files):
                    if Path(fname).suffix.lower() in self.config["extensions"]:
                        fp = os.path.join(root, fname)
                        entries.append((fp, get_file_hash(fp)))

        if not force:
            # Auto-detect stale pre-tag hashes: if the majority of already-done
            # tracks show hash mismatches it almost certainly means the DB was
            # built by an older version that stored the hash before writing the
            # BPM tag.  Refresh stored hashes in-place so the upcoming
            # bulk_register_pending doesn't re-queue the whole library.
            existing = self.db.get_all_file_hashes()
            entry_map = dict(entries)
            done_tracked = [(fp, h) for fp, (h, s, _l) in existing.items()
                            if s == "done" and not _l and fp in entry_map]
            if done_tracked:
                mismatches = sum(1 for fp, h in done_tracked if h != entry_map[fp])
                ratio = mismatches / len(done_tracked)
                if mismatches > 10 and ratio > 0.5:
                    log.warning(
                        "Hash mismatch on %.0f%% of done tracks (%d/%d) — "
                        "auto-refreshing stored hashes (stale pre-tag hashes detected; "
                        "this happens once after upgrading from an older version)",
                        ratio * 100, mismatches, len(done_tracked),
                    )
                    self.db.refresh_hashes()
                    # Recompute entries so bulk_register uses the fresh hashes
                    entries = [(fp, get_file_hash(fp)) for fp, _ in entries]

        self.db.bulk_register_pending(entries, force=force)
        log.info("Scan phase 1 complete — %d audio files registered", len(entries))

        # Detect files that were previously tracked but are no longer on disk.
        # Locked tracks are intentionally excluded — they may live on an external
        # drive that is temporarily unmounted and we don't want to lose the lock.
        discovered_paths = {fp for fp, _ in entries}
        all_tracked = self.db.get_all_file_hashes()
        def _offline(fp: str) -> bool:
            return any(fp.startswith(r.rstrip("/\\") + sep) for r in offline_roots
                       for sep in ("/", "\\"))
        deleted_paths = {
            fp for fp, (_hash, status, locked) in all_tracked.items()
            if fp not in discovered_paths and not locked and status != "deleted"
            and not _offline(fp)
        }
        if deleted_paths:
            log.info("Detected %d deleted file(s) — marking as deleted in DB", len(deleted_paths))
            self.db.mark_deleted_bulk(deleted_paths)

        # Phase 2 — processing: work through every pending track.
        # bulk_register_pending already filtered out locked + (when !force)
        # unchanged done tracks, so everything in the queue needs analysis.
        queue = self.db.get_pending_tracks()
        log.info("Scan phase 2 — %d tracks queued for analysis", len(queue))

        self.progress.start(len(queue))
        counts = self._process_files_parallel(queue, force=True)
        self.progress.finish()
        # A forced pass rewrote every tag behind an unchanged mtime.
        self._finish_scan(counts, "Scan", full_rescan=force)
        self.index_tags()
        if not self._stop_event.is_set():
            self.fingerprint_pending()
            self.link_copies()
        return counts

    # ── song identity (step 4 of docs/plans/users-and-libraries.md) ──────────
    def _fingerprint(self, file_path: str, file_hash: str) -> bool:
        from ..bpm import fingerprint as fpmod
        if not fpmod.enabled(self.config):
            return False
        try:
            res = fpmod.fingerprint_file(file_path)
            self.db.set_fingerprint(file_path, res[0] if res else None, file_hash)
            return res is not None
        except Exception as exc:  # a fingerprint is never worth failing a scan
            log.warning("Fingerprint failed for %s: %s", Path(file_path).name, exc)
            return False

    def fingerprint_pending(self) -> int:
        """Fingerprint every analysed file that has none yet (or changed since):
        the one-off pass after upgrading, then only new files. Stops with the
        scan; picks up where it left off."""
        from ..bpm import fingerprint as fpmod
        if not fpmod.enabled(self.config):
            return 0
        from .. import activity
        done = 0
        with activity.track("fingerprints", "Fingerprinting the library"):
            while not self._stop_event.is_set():
                batch = self.db.tracks_needing_fingerprint(50)
                if not batch:
                    break
                for row in batch:
                    if self._stop_event.is_set():
                        break
                    self._pause_event.wait()
                    if not self._fingerprint(row["file_path"], row["file_hash"]):
                        # unreadable: remember the hash so it isn't retried every pass
                        self.db.set_fingerprint(row["file_path"], None, row["file_hash"])
                    done += 1
        if done:
            log.info("Fingerprints: %d file(s) done", done)
        return done

    def link_copies(self) -> dict:
        """Link copies of one song. Fingerprints join in once every file has one
        (the first full pass runs after the backfill)."""
        from ..bpm import fingerprint as fpmod
        use_fp = fpmod.enabled(self.config) and self.db.fingerprint_counts()["left"] == 0
        try:
            res = self.db.run_linking(use_fingerprints=use_fp)
        except Exception as exc:
            log.warning("Linking copies failed: %s", exc)
            return {"linked": 0, "groups": 0, "review": 0, "healed": 0}
        if res["linked"] or res["healed"]:
            log.info("Copies: %d linked into their song, %d song(s) moved to a remaining copy",
                     res["linked"], res["healed"])
        return res

    def index_tags(self) -> int:
        """Read mutagen metadata into the DB for rows whose tags are unread or
        whose file changed (grabber library-match index). Gated by index_tags."""
        if not self.config.get("index_tags", True):
            return 0
        from ..bpm.tags import read_tags
        from ..text import normalize_artist, normalize_title

        rows = self.db.get_tracks_needing_tag_index()
        updated = 0
        for row in rows:
            fp = row["file_path"]
            if not os.path.exists(fp):
                continue
            tags = read_tags(fp)
            tags["norm_title"] = normalize_title(tags.get("title"))
            tags["norm_artist"] = normalize_artist(tags.get("artist"))
            self.db.update_track_tags(fp, tags, get_file_hash(fp))
            updated += 1
        if updated:
            log.info("Tag index: updated metadata for %d track(s)", updated)
        return updated

    def scan_review(self) -> dict:
        """Re-analyze only flagged, errored, or librosa-only tracks."""
        self._stop_event.clear()
        self._pause_event.set()
        self.progress.set_paused(False)

        queue = self.db.get_reanalysis_queue()
        log.info("scan_review: %d tracks queued for re-analysis", len(queue))

        self.progress.start(len(queue))
        counts = self._process_files_parallel(queue, force=True)
        self.progress.finish()
        # Re-analyzed in place: same unchanged-mtime problem as a forced scan.
        self._finish_scan(counts, "scan_review", full_rescan=True)
        return counts

    def reanalyze_paths(self, paths: list[str]) -> dict:
        """Re-analyze the tracks picked on the Library page (locked ones are left
        alone). Runs as a scan, so the scan card shows its progress."""
        self._stop_event.clear()
        self._pause_event.set()
        self.progress.set_paused(False)

        queue = [p for p in paths if os.path.exists(p)
                 and not (self.db.get_track(p) or {}).get("locked")]
        log.info("reanalyze: %d picked tracks queued for re-analysis", len(queue))

        self.progress.start(len(queue))
        counts = self._process_files_parallel(queue, force=True)
        self.progress.finish()
        self._finish_scan(counts, "reanalyze", full_rescan=True)
        return counts

    def retry_errors(self) -> dict:
        """Re-analyze only tracks with status='error'."""
        self._stop_event.clear()
        self._pause_event.set()
        self.progress.set_paused(False)

        queue = self.db.get_error_tracks()
        log.info("retry_errors: %d error tracks queued", len(queue))

        self.progress.start(len(queue))
        counts = self._process_files_parallel(queue, force=True)
        self.progress.finish()
        # Re-analyzed in place: same unchanged-mtime problem as a forced scan.
        self._finish_scan(counts, "retry_errors", full_rescan=True)
        return counts

    def report(self) -> dict:
        conf_thr = self.config["review_confidence_threshold"]
        bpm_min  = self.config["bpm_min"]
        bpm_max  = self.config["bpm_max"]

        suspicious = self.db.get_suspicious(conf_thr, bpm_min, bpm_max)
        log.info("Report: %d suspicious tracks found", len(suspicious))

        report_path = self.config.get("report_path", "/data/review_report.csv")
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)

        with open(report_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "file_path", "bpm", "bpm_dr", "bpm_es", "bpm_lb",
                "bpm_confidence", "detector", "needs_review", "reasons",
            ])
            writer.writeheader()
            for t in suspicious:
                reasons = _build_reasons(t, conf_thr, bpm_min, bpm_max)
                bpm_str = f"{t['bpm']:.1f} BPM" if t["bpm"] is not None else "no BPM"
                log.info("  [%s] %s — %s", "; ".join(reasons), Path(t["file_path"]).name, bpm_str)
                writer.writerow({
                    "file_path":      t["file_path"],
                    "bpm":            t["bpm"],
                    "bpm_dr":         t["bpm_dr"],
                    "bpm_es":         t.get("bpm_es"),
                    "bpm_lb":         t["bpm_lb"],
                    "bpm_confidence": t["bpm_confidence"],
                    "detector":       t["detector"],
                    "needs_review":   t["needs_review"],
                    "reasons":        "; ".join(reasons),
                })

        log.info("Report written to %s", report_path)
        if self.notifier and suspicious:
            self.notifier.send_report(suspicious)

        return {"suspicious": len(suspicious), "report_path": report_path}

    def _watch_roots(self, observer, handler, watched: dict) -> None:
        """Follow the enabled, online folders: schedule new roots, drop removed
        ones. Runs at start and every minute, so a folder added in Settings is
        watched without a restart."""
        want = {f["path"] for f in self.db.scan_roots(self.config["music_dir"]) if f["online"]}
        for path in list(watched):
            if path not in want:
                observer.unschedule(watched.pop(path))
                log.info("Stopped watching %s", path)
        for path in sorted(want - set(watched)):
            try:
                watched[path] = observer.schedule(handler, path, recursive=True)
                log.info("Watching %s for new/updated files...", path)
            except OSError as exc:
                log.warning("Cannot watch %s: %s", path, exc)

    def _identity_backfill(self):
        try:
            self.index_tags()
            self.fingerprint_pending()
            self.link_copies()
        except Exception as exc:
            log.warning("Identity backfill stopped: %s", exc)

    def watch(self):
        handler = WatchHandler(self)
        threading.Thread(target=handler.drain_pending, daemon=True).start()
        # The one-off fingerprint pass for existing libraries, in the background.
        threading.Thread(target=self._identity_backfill, name="identity-backfill",
                         daemon=True).start()

        observer = Observer()
        watched: dict = {}
        self._watch_roots(observer, handler, watched)
        observer.start()

        try:
            while not self._stop_event.is_set():
                time.sleep(60)
                if self.notifier:
                    self.notifier.flush()
                try:
                    self._watch_roots(observer, handler, watched)
                except Exception as exc:  # never let a folder check stop the watcher
                    log.warning("Folder check failed: %s", exc)
        except KeyboardInterrupt:
            pass
        log.info("Shutting down watcher...")
        observer.stop()
        observer.join()
