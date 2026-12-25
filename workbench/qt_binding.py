"""One Qt 6 binding per process. Prefer the project's offline PyQt6 runtime."""
import os
import sys
from importlib.util import find_spec

if 'PySide6' not in sys.modules and find_spec('PyQt6'):
    from PyQt6 import QtCore as C, QtGui as G, QtWidgets as Q, QtSvg
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtTest import QTest
    os.environ['PYQTGRAPH_QT_LIB']='PyQt6'
else:
    from PySide6 import QtCore as C, QtGui as G, QtWidgets as Q, QtSvg
    from PySide6.QtCore import Signal
    from PySide6.QtTest import QTest
    os.environ['PYQTGRAPH_QT_LIB']='PySide6'

Qt, QRect, QTimer, QProcess, QThread = C.Qt,C.QRect,C.QTimer,C.QProcess,C.QThread
QPainter,QPen,QColor,QFont,QLinearGradient,QImage = G.QPainter,G.QPen,G.QColor,G.QFont,G.QLinearGradient,G.QImage
