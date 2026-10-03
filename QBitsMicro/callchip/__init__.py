# coding=utf-8
"""
callchip package: CallChipWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .callchip import CallChipWidget
except:
    from callchip import CallChipWidget

__all__ = ['CallChipWidget']  # type: list[str]
