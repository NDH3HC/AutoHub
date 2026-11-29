"""Optional real PowerPoint integration tests. Windows only; runs only when AUTOHUB_RUN_COM_TESTS=1.

These start a private, hidden PowerPoint instance, export to a temporary folder, and quit only that instance.
They are skipped by default so the suite runs on machines without PowerPoint.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from pptx import Presentation

from app.core.pptx.powerpoint_com_engine import PowerPointComEngine

pytestmark = [
    pytest.mark.com,
    pytest.mark.skipif(sys.platform != "win32", reason="PowerPoint COM is Windows only"),
    pytest.mark.skipif(os.environ.get("AUTOHUB_RUN_COM_TESTS") != "1", reason="set AUTOHUB_RUN_COM_TESTS=1 to run"),
]


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    presentation = Presentation()
    for title in ("Cover", "Overview"):
        presentation.slides.add_slide(presentation.slide_layouts[5]).shapes.title.text = title
    path = tmp_path / "integration.pptx"
    presentation.save(str(path))
    return path


def test_real_powerpoint_exports_pdf_and_quits_its_own_instance(deck, tmp_path) -> None:
    out = tmp_path / "out.pdf"
    with PowerPointComEngine(deck) as engine:
        engine.open()
        engine.export_pdf(out)
        assert engine.owns_application is True
    assert out.read_bytes().startswith(b"%PDF"), "real PowerPoint must produce a valid PDF"


def test_real_powerpoint_exports_png_images_in_order(deck, tmp_path) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        paths = engine.export_slide_images(tmp_path / "images", image_format="png")
    assert len(paths) == 2
    assert all(path.read_bytes().startswith(b"\x89PNG") for path in paths)
