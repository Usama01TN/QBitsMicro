# coding=utf-8
"""
holdbutton package: HoldButtonWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .holdbutton import HoldButtonWidget
except:
    from holdbutton import HoldButtonWidget

__all__ = ['HoldButtonWidget']  # type: list[str]
