# coding=utf-8
"""
squishswitch package: SquishSwitchWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .squishswitch import SquishSwitchWidget
except:
    from squishswitch import SquishSwitchWidget

__all__ = ['SquishSwitchWidget']  # type: list[str]
