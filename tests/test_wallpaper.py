"""Fond d'écran en mosaïque : choix des titres, assemblage, remplacement des échecs (affiches factices, sans réseau)."""
import sys
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import make_wallpaper as mw  # noqa: E402


def cand(i, kind="movies", **kw):
    base = {"title": f"{kind[0].upper()}{i}", "year": 2000 + i % 25, "poster_url": f"https://image.tmdb.org/t/p/w500/{kind}{i}.jpg",
            "popularity": float(i), "votes": 1000 + i, "rating": 6 + (i % 30) / 10}
    return {**base, **kw}


def catalogue(n=60, kind="movies"):
    return {kind: [cand(i, kind) for i in range(n)]}


def solid(color, size=(150, 225)):
    return Image.new("RGB", size, color)


def test_popular_selection_takes_the_most_popular_titles_and_a_reserve():
    picked = mw.select_candidates(catalogue(100), count=10, mode="popular")
    assert len(picked) == int(10 * mw.POOL_FACTOR) + 1
    assert {c["title"] for c in picked} == {f"M{i}" for i in range(99, 99 - len(picked), -1)}


def test_modes_pick_what_they_say():
    cat = catalogue(50)
    assert min(c["year"] for c in mw.select_candidates(cat, 5, "recent")) >= 2021   # années les plus récentes d'abord
    rated = mw.select_candidates(cat, 5, "rated")
    assert min(c["rating"] for c in rated) >= 8.3                     # les 7 mieux notés sur 50
    assert len({c["title"] for c in mw.select_candidates(cat, 20, "random", seed=1)}) == 27
    assert [c["title"] for c in mw.select_candidates(cat, 20, "random", seed=1)] != \
        [c["title"] for c in mw.select_candidates(cat, 20, "random", seed=2)]


def test_selection_is_deterministic_for_a_seed_and_shuffled():
    a = [c["title"] for c in mw.select_candidates(catalogue(100), 20, "popular", seed=7)]
    assert a == [c["title"] for c in mw.select_candidates(catalogue(100), 20, "popular", seed=7)]
    assert a != sorted(a, key=lambda t: -int(t[1:]))                                    # pas dans l'ordre du classement


def test_titles_without_poster_or_with_a_shared_poster_are_ignored():
    cat = {"movies": [cand(1, poster_url=None), cand(2, poster_url=""), cand(3, poster_url=float("nan")),
                      cand(4, poster_url="https://x/a.jpg"), cand(5, poster_url="https://x/a.jpg", popularity=99.0),
                      cand(6)]}
    picked = mw.select_candidates(cat, 10, "popular")
    assert sorted(c["title"] for c in picked) == ["M5", "M6"]                           # un seul « a.jpg » (le plus populaire)


def test_movies_and_series_share_the_slots_equally():
    cat = {**catalogue(100, "movies"), **catalogue(100, "series")}
    picked = mw.select_candidates(cat, 20, "popular")
    kinds = [c["kind"] for c in picked]
    assert abs(kinds.count("movies") - kinds.count("series")) <= 1 and len(picked) == 27


def test_nan_values_never_crash_the_sort():
    cat = {"movies": [cand(1, popularity=float("nan")), cand(2, popularity=None), cand(3, popularity=5.0)]}
    assert mw.select_candidates(cat, 3, "popular")[0]["title"] in {"M3", "M1", "M2"}
    assert [c["title"] for c in mw.select_candidates({"movies": cat["movies"]}, 1, "popular", seed=0)][:1]


@pytest.mark.parametrize("tile, expected", [(60, "w92"), (100, "w154"), (154, "w154"), (160, "w185"), (300, "w342"),
                                           (2000, "w780")])
def test_poster_url_uses_the_smallest_size_that_covers_the_tile(tile, expected):
    url = mw.poster_url_for("https://image.tmdb.org/t/p/w500/abc.jpg", tile)
    assert url == f"https://image.tmdb.org/t/p/{expected}/abc.jpg"


def test_compose_places_posters_in_reading_order_and_has_the_right_size():
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255)]
    image = mw.compose([solid(c) for c in colors], cols=3, rows=2, tile_width=40, dim=0, vignette=0)
    assert image.size == (120, 120)                                                     # 3 × 40, 2 × 60
    for i, color in enumerate(colors):
        x, y = (i % 3) * 40 + 20, (i // 3) * 60 + 30
        assert image.getpixel((x, y)) == color


def test_compose_crops_posters_to_the_2_3_ratio():
    wide = Image.new("RGB", (400, 100), (10, 200, 30))                                  # paysage : recadré, pas déformé
    image = mw.compose([wide], cols=1, rows=1, tile_width=60, dim=0, vignette=0)
    assert image.size == (60, 90) and image.getpixel((30, 45)) == (10, 200, 30)


def test_dim_and_vignette_darken_the_image_and_the_edges_more_than_the_centre():
    posters = [solid((200, 200, 200)) for _ in range(9)]
    plain = mw.compose(posters, 3, 3, 40, dim=0, vignette=0)
    dimmed = mw.compose(posters, 3, 3, 40, dim=0.5, vignette=0)
    assert plain.getpixel((60, 90))[0] == 200 and 95 <= dimmed.getpixel((60, 90))[0] <= 105
    vignetted = mw.compose(posters, 3, 3, 40, dim=0, vignette=0.6)
    centre, corner = vignetted.getpixel((60, 90))[0], vignetted.getpixel((2, 2))[0]
    assert corner < centre <= 200 and corner < 120


def test_compose_requires_enough_posters():
    with pytest.raises(ValueError):
        mw.compose([solid("red")], cols=2, rows=2, tile_width=40)


def test_build_replaces_failed_downloads_with_the_reserve():
    candidates = [cand(i) for i in range(12)]
    failing = {"movies1.jpg", "movies3.jpg"}
    seen = []

    def fetch(url):
        seen.append(url)
        return None if url.rsplit("/", 1)[-1] in failing else solid((i_color(url), 50, 50))

    def i_color(url):
        return int(url.rsplit("movies", 1)[-1].split(".")[0]) * 10

    image, distinct, failed = mw.build(candidates, fetch, cols=3, rows=3, tile_width=30, dim=0, vignette=0, workers=1)
    assert (distinct, failed) == (9, 2) and image.size == (90, 135)
    assert len({image.getpixel((x * 30 + 15, y * 45 + 22))[0] for x in range(3) for y in range(3)}) == 9


def test_build_repeats_posters_when_there_are_not_enough_and_never_when_none_work():
    candidates = [cand(i) for i in range(3)]
    image, distinct, failed = mw.build(candidates, lambda url: solid("red"), cols=3, rows=3, tile_width=30, workers=1)
    assert distinct == 3 and failed == 0 and image.size == (90, 135)
    with pytest.raises(SystemExit):
        mw.build(candidates, lambda url: None, cols=2, rows=2, tile_width=30, workers=1)


def test_default_grid_is_16_by_9():
    args = mw.parse_args([])
    width, height = args.cols * args.tile_width, args.rows * round(args.tile_width * mw.POSTER_RATIO)
    assert abs(width / height - 16 / 9) < 0.001
    assert args.kinds == ["movies"] and args.output == ROOT / "static" / "wallpaper.jpg"


@pytest.mark.parametrize("argv", [["--kinds", "films"], ["--dim", "1"], ["--cols", "0"], ["--tile-width", "5"]])
def test_bad_arguments_are_rejected(argv):
    with pytest.raises(SystemExit):
        mw.parse_args(argv)


def test_main_writes_a_jpeg_and_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mw, "load_candidates", lambda source, kinds: catalogue(40))
    monkeypatch.setattr(mw, "make_fetcher", lambda tile_width: (lambda url: solid((120, 30, 30))))
    out = tmp_path / "sub" / "wall.jpg"
    mw.main(["--cols", "4", "--rows", "3", "--tile-width", "40", "--output", str(out), "--dry-run"])
    assert not out.exists() and "12 places" in capsys.readouterr().out
    mw.main(["--cols", "4", "--rows", "3", "--tile-width", "40", "--output", str(out)])
    with Image.open(out) as saved:
        assert saved.format == "JPEG" and saved.size == (160, 180)
