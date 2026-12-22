# coding=utf-8
"""
activityribbon package: ActivityRibbonWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .activityribbon import ActivityRibbonWidget
except ImportError:
    from activityribbon import ActivityRibbonWidget

__all__ = ['ActivityRibbonWidget']  # type: list[str]
