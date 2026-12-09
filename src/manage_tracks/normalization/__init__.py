"""Artist name normalization utilities."""

from __future__ import annotations

from manage_tracks.normalization import mapping, strips


def normalize_artist(artist: str) -> str:
    """Normalize an artist name to account for punctuation, casing, and features.

    This method also strips out any collaborating or 'featured' artists.

    :param artist: Artist to normalize.
    :return: Normalized artist name.
    """
    if artist in mapping.NORMALIZATIONS:
        return mapping.NORMALIZATIONS[artist]
    return _normalize_featuring(artist)


def _normalize_featuring(artist: str) -> str:
    """Strip out collaborating and 'featured' artists.

    :param artist: Artist to normalize.
    :return: Normalized artist name.
    """
    stripped_artist: str = artist
    for value in strips.STRIPPED_NAMES:
        if value in artist:
            stripped_artist = value
            break
    return stripped_artist
