# coding=utf-8
"""
chapterrail package: ChapterRailWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .chapterrail import ChapterRailWidget
except ImportError:
    from chapterrail import ChapterRailWidget

__all__ = ['ChapterRailWidget']  # type: list[str]
