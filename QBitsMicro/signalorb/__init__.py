# coding=utf-8
"""
signalorb package: SignalOrbWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .signalorb import SignalOrbWidget
except ImportError:
    from signalorb import SignalOrbWidget

__all__ = ['SignalOrbWidget']  # type: list[str]
