#coding=utf-8
""" CSeq Program Analysis Framework
    lazy sequentialisation: wait converter module

Simply split __cs_cond_wait() into two separate function calls,
to add one context-switch point in __cs_cond_wait().
This allows the lazyseq module to insert a context-switch pount in the middle.

Author:
	Omar Inverso

Changes:
	2020.04.26  the call being transformed can occur within a complex expression
    2020.03.24 (CSeq 2.0)
    2019.11.23 [SV-COMP 2020] bugfix: avoid inserting newlines as they break linemapping
    2019.11.15 (CSeq 1.9) pycparser
    2019.11.15  no longer mapping pthread_xyz function identifiers (and using consistent names for cont_wait_1 etc.)
    2016.10.05  add support for pthread barrier wait function call (experimental)
    2015.07.10  1st version

To do:
	- this pass should be merged into the lazy schema

"""
import pycparserext.ext_c_parser, pycparser.c_ast, pycparserext.ext_c_generator
import core.module, core.parser, core.utils


class insertLabel(core.module.Translator):
	
	def loadfromstring(self, string, env):
		m = genCodeWithoutFuncdef()
		m.initparams(env)
		m.loadfromstring(string, env)
		self.codeWithoutFuncdef = m.output
		self.funcdict = m.funcdic
		# print("insertLabel:")
		# print(codeWithoutFuncdef)
		# print(self.output)
		
		super(self.__class__,self).loadfromstring(string,env)
		
		
		
class genCodeWithoutFuncdef(core.module.Translator):
	funcdic = []
	
	def visit_FuncDef(self,n):
		self.funcdic.append(n.decl.name)
		return ''

