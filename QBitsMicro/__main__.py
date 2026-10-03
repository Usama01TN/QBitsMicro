# coding=utf-8
"""
python -m QBitsMicro: open the gallery.
"""
from sys import exit

try:
    from .gallery import main
except:
    from gallery import main

exit(main())
