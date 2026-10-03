# coding=utf-8
"""
pulseheart package: PulseHeartWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .pulseheart import PulseHeartWidget
except:
    from pulseheart import PulseHeartWidget

__all__ = ['PulseHeartWidget']  # type: list[str]
