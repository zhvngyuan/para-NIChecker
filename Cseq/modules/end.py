""" CSeq C Sequentialization Framework
	mapper module

	dummy module for no output


	written by Omar Inverso.
"""
VERSION = 'end-2019.07.10'
"""

Changelog:
	-
"""

import os, sys, getopt, time, signal, subprocess, shlex
import math
from threading import Timer
import pycparser.c_parser, pycparser.c_ast, pycparser.c_generator
import core.module, core.parser, core.utils
from core.module import ModuleError


class end(core.module.BasicModule):
	def loadfromstring(self, string, env):
		self.output = ""