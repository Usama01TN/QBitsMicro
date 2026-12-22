# coding=utf-8
"""
flyingbutton package: FlyingButtonWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .flyingbutton import FlyingButtonWidget
except ImportError:
    from flyingbutton import FlyingButtonWidget

__all__ = ['FlyingButtonWidget']  # type: list[str]
