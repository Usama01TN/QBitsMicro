# coding=utf-8
"""
ghostcomplete package: GhostCompleteWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .ghostcomplete import GhostCompleteWidget
except ImportError:
    from ghostcomplete import GhostCompleteWidget

__all__ = ['GhostCompleteWidget']  # type: list[str]
