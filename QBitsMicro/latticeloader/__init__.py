# coding=utf-8
"""
latticeloader package: LatticeLoaderWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .latticeloader import LatticeLoaderWidget
except:
    from latticeloader import LatticeLoaderWidget

__all__ = ['LatticeLoaderWidget']  # type: list[str]
