"""The composed BPMDatabase — track index, BPM results, playlists and accounts."""

from .base import _DBBase
from .account_settings import AccountSettingsMixin
from .api_keys import ApiKeysMixin
from .dedup import DedupMixin
from .folders import FoldersMixin
from .library import LibraryMixin
from .identity import IdentityMixin
from .jobs import JobsMixin
from .links import LinksMixin
from .nd_sync import NdSyncMixin
from .players import PlayersMixin
from .playlists import PlaylistsMixin
from .ratings import RatingsMixin
from .runs import RunsMixin
from .stats_summary import StatsSummaryMixin
from .subsonic import SubsonicMixin
from .tracks import TracksMixin


class BPMDatabase(TracksMixin, PlaylistsMixin, PlayersMixin, RunsMixin, SubsonicMixin,
                  RatingsMixin, StatsSummaryMixin, LinksMixin, IdentityMixin, FoldersMixin, DedupMixin, LibraryMixin,
                  NdSyncMixin, ApiKeysMixin, AccountSettingsMixin, JobsMixin,
                  _DBBase):
    """SQLite database (WAL). Behaviour is unchanged from the former single
    db.py module; the query surface is split into mixins by domain."""
