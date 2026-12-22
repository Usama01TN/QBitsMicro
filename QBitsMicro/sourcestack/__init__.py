# coding=utf-8
"""
sourcestack package: SourceStackWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .sourcestack import SourceStackWidget
except ImportError:
    from sourcestack import SourceStackWidget

__all__ = ['SourceStackWidget']  # type: list[str]
