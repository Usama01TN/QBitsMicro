# coding=utf-8
"""
peekrating package: PeekRatingWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .peekrating import PeekRatingWidget
except:
    from peekrating import PeekRatingWidget

__all__ = ['PeekRatingWidget']  # type: list[str]
