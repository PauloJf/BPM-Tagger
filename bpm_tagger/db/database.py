"""The composed BPMDatabase — track index, BPM results, playlists and accounts."""

from .base import _DBBase
from .dedup import DedupMixin
from .folders import FoldersMixin
from .library import LibraryMixin
from .identity import IdentityMixin
from .links import LinksMixin
from .players import PlayersMixin
from .playlists import PlaylistsMixin
from .ratings import RatingsMixin
from .runs import RunsMixin
from .stats_summary import StatsSummaryMixin
from .subsonic import SubsonicMixin
from .tracks import TracksMixin


class BPMDatabase(TracksMixin, PlaylistsMixin, PlayersMixin, RunsMixin, SubsonicMixin,
                  RatingsMixin, StatsSummaryMixin, LinksMixin, IdentityMixin, FoldersMixin, DedupMixin, LibraryMixin,
                  _DBBase):
    """SQLite database (WAL). Behaviour is unchanged from the former single
    db.py module; the query surface is split into mixins by domain."""
