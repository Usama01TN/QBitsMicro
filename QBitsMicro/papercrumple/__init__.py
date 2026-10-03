# coding=utf-8
"""
papercrumple package: PaperCrumpleWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .papercrumple import PaperCrumpleWidget
except:
    from papercrumple import PaperCrumpleWidget

__all__ = ['PaperCrumpleWidget']  # type: list[str]
