# coding=utf-8
"""
swipetoast package: SwipeToastWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .swipetoast import SwipeToastWidget
except:
    from swipetoast import SwipeToastWidget

__all__ = ['SwipeToastWidget']  # type: list[str]
