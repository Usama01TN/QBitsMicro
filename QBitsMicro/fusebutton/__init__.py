# coding=utf-8
"""
fusebutton package: FuseButtonWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .fusebutton import FuseButtonWidget
except:
    from fusebutton import FuseButtonWidget

__all__ = ['FuseButtonWidget']  # type: list[str]
