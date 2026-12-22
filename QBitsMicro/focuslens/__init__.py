# coding=utf-8
"""
focuslens package: FocusLensWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .focuslens import FocusLensWidget
except ImportError:
    from focuslens import FocusLensWidget

__all__ = ['FocusLensWidget']  # type: list[str]
