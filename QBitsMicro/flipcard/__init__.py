# coding=utf-8
"""
flipcard package: FlipCardWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .flipcard import FlipCardWidget
except:
    from flipcard import FlipCardWidget

__all__ = ['FlipCardWidget']  # type: list[str]
