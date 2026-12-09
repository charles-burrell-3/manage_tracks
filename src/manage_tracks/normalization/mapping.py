"""Explicit artist name normalization mappings."""

from __future__ import annotations

from manage_tracks.normalization import keys

NORMALIZATIONS: dict[str, str] = {
    "Adam & the Ants": keys.ADAM_ANT,
    "Algiers 1": keys.ALGIERS,
    "Afro-Mystik": keys.AFRO_MYSTIC,
    "Aquabats": keys.AQUABATS,
    "The Aquabats": keys.AQUABATS,
    "Beatles": keys.BEATLES,
    "e.s.t": keys.EST,
    "e.s.t.": keys.EST,
    "E.S.T": keys.EST,
    "Esbjorn Svensson Trio": keys.EST,
    "The Eric Gales Band": keys.ERIC_GALES,
    "K.C. & The Sunshine Band": "KC & The Sunshine Band",
    "Kool and the Gang": "Kool & The Gang",
    "Primitives": "The Primatives",
    "Smashing Pumpkins": "The Smashing Pumpkins",
    "Big Audio": "Big Audio Dynamite",
    "People Under The Stairs": "People Under the Stairs",
    "Public Image Ltd.": "Public Image Limited",
    "Siouxse & the Banshees": keys.SATB,
    "Siouxse and the Banshees": keys.SATB,
    "The B-52's": "The B-52s",
    "The Future Sound of London": "The Future Sound Of London",
    "Was Not Was": "Was (Not Was)",
    "Flim & The BB's": keys.FLIMM,
    "Flim & the BB´s": keys.FLIMM,
    "Flim And The B.B.'s": keys.FLIMM,
    "Anderson .Paak": "Paak Anderson",
    "Husker Du": "Hüsker Dü",
    "STS9": "Sound Tribe Sector 9",
    "ToTo": "Toto",
    "feist": "Feist",
    "modest mouse": "Modest Mouse",
    "mullos": "Mullos",
    "soundscape": "Soundscape",
    "Morse, Ella Mae with Big Dave & His Orchestra": keys.ELLA,
    "Morse, Ella Mae": keys.ELLA,
    "Paul Kantner, Grace Slick and David Freiberg": (
        "Paul Kantner and Grace Slick and David Freiberg"
    ),
    "Bob Marley & The Wailers": keys.BMARL,
    "Bob Marley & the Wailers": keys.BMARL,
    "Bob Marley and the Wailers": keys.BMARL,
}
