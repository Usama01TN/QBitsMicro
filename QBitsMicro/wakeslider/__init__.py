# coding=utf-8
"""
wakeslider package: WakeSliderWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .wakeslider import WakeSliderWidget
except:
    from wakeslider import WakeSliderWidget

__all__ = ['WakeSliderWidget']  # type: list[str]
