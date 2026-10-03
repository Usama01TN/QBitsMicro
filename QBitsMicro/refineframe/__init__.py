# coding=utf-8
"""
refineframe package: RefineFrameWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .refineframe import RefineFrameWidget
except:
    from refineframe import RefineFrameWidget

__all__ = ['RefineFrameWidget']  # type: list[str]
