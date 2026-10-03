# coding=utf-8
"""
slingbutton package: SlingButtonWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .slingbutton import SlingButtonWidget
except:
    from slingbutton import SlingButtonWidget

__all__ = ['SlingButtonWidget']  # type: list[str]
