"""Failures for reading an ECU Info Sheet. Messages are shown to the user and never contain passwords or cell values."""


class EcuInfoError(Exception):
    """The workbook cannot be read as an ECU Info Sheet."""
