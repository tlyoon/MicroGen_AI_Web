from types import SimpleNamespace

import pytest

from selenium_pipeline.original_figure_raster_preflight import inspect_material_image
from selenium_pipeline.quote_spatial_continuity import coherent_quote_occurrence


def raster_bbox(x):
    class Page:
        rect = SimpleNamespace(x0=0, x1=150, y0=0, y1=150)

        def get_pixmap(self, **_):
            return SimpleNamespace(width=48, height=48, samples=b"\0\xff" * 1152)

    return inspect_material_image(page=Page(), image={
        "width": 48, "height": 48, "bbox": (x, 0, 49, 48),
    })


def quote_match(x):
    words = [(x, 1, 10, 11, "contiguous", 0, 0, 0),
             (11, 1, 21, 11, "quote", 0, 0, 1)]
    page = SimpleNamespace(get_text=lambda *_, **__: words)
    return coherent_quote_occurrence(page, "contiguous quote", 0, 1)


def test_raster_rejects_boolean_bbox_coordinate():
    with pytest.raises(ValueError, match="dimensions or geometry invalid"):
        raster_bbox(True)


def test_raster_accepts_numeric_bbox_coordinate():
    assert raster_bbox(1)["original_image_bbox_pdf_pt"] == [1, 0, 49, 48]


def test_quote_rejects_boolean_word_coordinate():
    assert quote_match(True) is False


def test_quote_accepts_numeric_word_coordinate():
    assert quote_match(1) is True
