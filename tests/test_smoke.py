# coding=utf-8
"""
Headless smoke tests: every demo opens, animates, resizes and closes without a Python exception, and the
root package exports everything it declares.
"""
from importlib import import_module
from pytest import fixture, mark
from os import environ
import sys

environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from ManyQt.QtCore import QEventLoop, QTimer  # noqa: E402
from ManyQt.QtWidgets import QApplication  # noqa: E402
from QBitsMicro.gallery import COMPONENTS  # noqa: E402
import QBitsMicro  # noqa: E402


@fixture(scope='session')
def app():
    """
    :return: QApplication
    """
    return QApplication.instance() or QApplication([])


def spin(ms):
    """
    Run the Qt event loop for ms milliseconds.
    :param ms: int
    :return:
    """
    loop = QEventLoop()  # type: QEventLoop
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


@mark.parametrize('pkg', [c[0] for c in COMPONENTS])
def test_demo_runs(app, pkg):
    """
    :param app: QApplication
    :param pkg: str | unicode | QString
    :return:
    """
    errors = []
    previous = sys.excepthook
    sys.excepthook = lambda kind, value, tb: errors.append(value)
    try:
        window = import_module('QBitsMicro.{}.mainwindow'.format(pkg)).MainWindow()
        window.show()
        spin(400)
        window.resize(int(window.width() * 0.7), int(window.height() * 0.8))
        spin(300)
        window.close()
        window.deleteLater()
        spin(50)
    finally:
        sys.excepthook = previous
    assert not errors, errors


def test_exports():
    """
    :return:
    """
    assert QBitsMicro.__version__
    assert len(COMPONENTS) == 51
    assert len(set(pkg for pkg, name, category, summary in COMPONENTS)) == len(COMPONENTS)
    for pkg, name, category, summary in COMPONENTS:
        widget = name + 'Widget'
        assert widget in QBitsMicro.__all__
        assert getattr(QBitsMicro, widget) is getattr(import_module('QBitsMicro.' + pkg), widget)
    for name in QBitsMicro.__all__:
        assert hasattr(QBitsMicro, name), name


def teardown_module(module):
    """
    Join PaperCrumple's background simulation threads before the interpreter exits.
    :param module: module
    :return:
    """
    from QBitsMicro.papercrumple.papercrumple import stopWorkers
    stopWorkers()
