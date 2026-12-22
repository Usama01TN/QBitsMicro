# coding=utf-8
"""
trimrange package: TrimRangeWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .trimrange import TrimRangeWidget
except ImportError:
    from trimrange import TrimRangeWidget

__all__ = ['TrimRangeWidget']  # type: list[str]
