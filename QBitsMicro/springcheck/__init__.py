# coding=utf-8
"""
springcheck package: SpringCheckWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .springcheck import SpringCheckWidget
except:
    from springcheck import SpringCheckWidget

__all__ = ['SpringCheckWidget']  # type: list[str]
