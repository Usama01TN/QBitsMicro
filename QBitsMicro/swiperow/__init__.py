# coding=utf-8
"""
swiperow package: SwipeRowWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .swiperow import SwipeRowWidget
except:
    from swiperow import SwipeRowWidget

__all__ = ['SwipeRowWidget']  # type: list[str]
