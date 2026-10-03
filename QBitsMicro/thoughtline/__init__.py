# coding=utf-8
"""
thoughtline package: ThoughtLineWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .thoughtline import ThoughtLineWidget
except:
    from thoughtline import ThoughtLineWidget

__all__ = ['ThoughtLineWidget']  # type: list[str]
