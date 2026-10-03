# coding=utf-8
"""
statusmark package: StatusMarkWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .statusmark import StatusMarkWidget
except:
    from statusmark import StatusMarkWidget

__all__ = ['StatusMarkWidget']  # type: list[str]
