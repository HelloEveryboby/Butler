import pytest


def test_imports():
    """Verify that the key core modules of Butler can be imported without errors."""
    pytest.importorskip("docx")
    from package.document.file_converter import convert_file

    assert convert_file is not None


def test_app_import():
    """Verify that butler_app main can be imported."""
    pytest.importorskip("textual")
    from butler.butler_app import main

    assert main is not None
