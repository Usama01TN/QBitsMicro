# coding=utf-8
"""
shredder package: ShredderWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .shredder import ShredderWidget
except:
    from shredder import ShredderWidget

__all__ = ['ShredderWidget']  # type: list[str]
