"""Failures for reading a System Matrix. Messages are shown to the user and never contain passwords or cell values."""


class SystemMatrixError(Exception):
    """The workbook cannot be read as a System Matrix."""
