# coding=utf-8
"""
jellyradio package: JellyRadioWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .jellyradio import JellyRadioWidget
except:
    from jellyradio import JellyRadioWidget

__all__ = ['JellyRadioWidget']  # type: list[str]
