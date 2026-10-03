# coding=utf-8
"""
glideselect package: GlideSelectWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .glideselect import GlideSelectWidget
except:
    from glideselect import GlideSelectWidget

__all__ = ['GlideSelectWidget']  # type: list[str]
