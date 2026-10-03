# coding=utf-8
"""
scrubfield package: ScrubFieldWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .scrubfield import ScrubFieldWidget
except:
    from scrubfield import ScrubFieldWidget

__all__ = ['ScrubFieldWidget']  # type: list[str]
