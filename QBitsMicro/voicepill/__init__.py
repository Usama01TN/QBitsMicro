# coding=utf-8
"""
voicepill package: VoicePillWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .voicepill import VoicePillWidget
except:
    from voicepill import VoicePillWidget

__all__ = ['VoicePillWidget']  # type: list[str]
