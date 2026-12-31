from pathlib import Path

from app import catalog, genres
from app.library import lookup

APP = Path(genres.__file__).parent


def test_main_genre_first():
    of = genres.of
    assert of("Mario Kart 64 (USA).z64", ("sports",)) == ("racing", "party")
    assert of("0168 - Mario Kart DS (U)(SCZ).nds", ("party", "racing"))[0] == "racing"
    assert of("Tetris 2 (USA, Europe) (Rev 1) (SGB Enhanced).gb", ("action",)) == ("puzzle",)
    assert of("Pokemon Pearl (v05) (U)(Legacy).nds", ("action", "adventure", "role-playing"))[0] == "role-playing"
    # The longest name counts, and only whole words.
    assert of("Mortal Kombat 4 (USA).z64", ()) == ("fighting",)
    assert of("Mortal Kombat Mythologies - Sub-Zero (USA).z64", ())[0] == "action"
    assert of("Tetrisphere (USA).z64", ("puzzle", "action")) == ("puzzle", "action")
    assert of("Doomsday (USA).gb", ("strategy",)) == ("strategy",)
    # Games without a line of their own: the more telling genre leads, and none is lost.
    assert of("Some Game (USA).nds", ("action", "adventure", "platformer")) == ("platformer", "action", "adventure")
    assert of("Some Game (USA).nds", ()) == ()


def test_table_is_sound():
    names = []
    for line in (APP / "genres.tsv").read_text("utf-8").splitlines():
        if not line.startswith("#"):
            name, found = line.split("\t")
            names.append(name)
            plain = name.removesuffix("*")
            assert genres.versions.file_key(f"{plain}.gb") == plain, name  # otherwise it never fits
            assert not found or set(found.split(",")) <= set(genres.ORDER), name
    assert len(names) == len(set(names))


def test_reaches_the_library(tmp_path):
    rom = tmp_path / "Mario Kart DS (Europe).nds"
    rom.write_bytes(b"MARIOKARTDS\0AMCP01" + bytes(100))
    assert set(catalog.lookup(rom).genres) == {"party", "racing"}
    assert lookup(rom).genres == ("racing", "party")
