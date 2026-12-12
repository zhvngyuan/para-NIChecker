#coding=utf-8
'''
Optimization of scheduling sequences: pattern analysis + interrupt masking analysis

'''

import pycparserext.ext_c_parser, pycparser.c_ast, pycparserext.ext_c_generator
import core.module, core.parser, core.utils

class SequenceReduction(core.module.Translator):
        
        def loadfromstring(self, string, env):
                m = genCodeWithoutFuncdef()
                m.initparams(env)
                m.loadfromstring(string, env)
                self.codeWithoutFuncdef = m.output
                self.funcdict = m.funcdic
                # print("SequenceReduction.py:")
                # print(m.funcdic)
                # print(self.funcdict)
                super(self.__class__,self).loadfromstring(string,env)
		
		
		
class genCodeWithoutFuncdef(core.module.Translator):
	funcdic = []
	
	def visit_FuncDef(self,n):
		self.funcdic.append(n.decl.name)
		return ''