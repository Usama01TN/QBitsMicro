# coding=utf-8
"""
belltoggle package: BellToggleWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .belltoggle import BellToggleWidget
except:
    from belltoggle import BellToggleWidget

__all__ = ['BellToggleWidget']  # type: list[str]
