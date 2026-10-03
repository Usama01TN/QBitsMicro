# coding=utf-8
"""
folderfloat package: FolderFloatWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .folderfloat import FolderFloatWidget
except:
    from folderfloat import FolderFloatWidget

__all__ = ['FolderFloatWidget']  # type: list[str]
