# coding=utf-8
"""
Entry point: the component gallery.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .gallery import main
except:
    from gallery import main

if __name__ == '__main__':
    from sys import exit

    exit(main())
