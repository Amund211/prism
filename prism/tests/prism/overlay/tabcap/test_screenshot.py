from prism.overlay.tabcap.screenshot import from_bgra


def test_from_bgra() -> None:
    # Two px: blue-green-red-pad per px
    image = from_bgra(bytes((1, 2, 3, 0, 4, 5, 6, 255)), 2, 1)
    assert image.mode == "RGB"
    assert image.size == (2, 1)
    assert [image.getpixel((x, 0)) for x in range(2)] == [(3, 2, 1), (6, 5, 4)]
