# coding=utf-8
"""
timewheel package: TimeWheelWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .timewheel import TimeWheelWidget
except ImportError:
    from timewheel import TimeWheelWidget

__all__ = ['TimeWheelWidget']  # type: list[str]
