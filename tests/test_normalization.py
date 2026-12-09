"""Unit tests for artist normalization constants, mappings, and stripping."""

from __future__ import annotations

import pytest

from manage_tracks.normalization import keys, normalize_artist


@pytest.mark.parametrize(
    ("raw_artist", "expected"),
    [
        ("Adam & the Ants", keys.ADAM_ANT),
        ("Algiers 1", keys.ALGIERS),
        ("Afro-Mystik", keys.AFRO_MYSTIC),
        ("Aquabats", keys.AQUABATS),
        ("The Aquabats", keys.AQUABATS),
        ("Beatles", keys.BEATLES),
        ("e.s.t.", keys.EST),
        ("Esbjorn Svensson Trio", keys.EST),
        ("The Eric Gales Band", keys.ERIC_GALES),
        ("Flim & the BB´s", keys.FLIMM),
        ("Morse, Ella Mae with Big Dave & His Orchestra", keys.ELLA),
        ("Siouxse and the Banshees", keys.SATB),
        ("Bob Marley and the Wailers", keys.BMARL),
        ("STS9", "Sound Tribe Sector 9"),
        ("feist", "Feist"),
        ("Husker Du", "Hüsker Dü"),
    ],
)
def test_normalize_artist_explicit_mappings(raw_artist: str, expected: str) -> None:
    """Explicitly mapped artist spellings resolve to their canonical names."""
    assert normalize_artist(raw_artist) == expected


@pytest.mark.parametrize(
    ("raw_artist", "expected"),
    [
        ("Michael Franti & Spearhead", "Michael Franti"),
        ("Prince & The Revolution", "Prince"),
        ("The Roots feat. Erykah Badu", "The Roots"),
        ("Esbjörn Svensson Trio with Guests", keys.EST),
        ("Unchanged Indie Band", "Unchanged Indie Band"),
    ],
)
def test_normalize_artist_strips_featuring(raw_artist: str, expected: str) -> None:
    """Collaborating/featured credits are stripped for known base artists."""
    assert normalize_artist(raw_artist) == expected
