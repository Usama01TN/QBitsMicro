# coding=utf-8
"""
codeslots package.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .codeslots import CodeSlotsWidget
except:
    from codeslots import CodeSlotsWidget

__all__ = ['CodeSlotsWidget']  # type: list[str]
