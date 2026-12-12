#coding=utf-8
# 若函数的实际参数是p++ 则改为 p 再加上p++;

""" CSeq Program Analysis Framework
    function tracker module
    
The purpose of this module is to generate a map
from line numbers in the input file to function identifiers.

The map (inputcoordstofunctions) is used later to build the counterexample
(the inlining will destroy all this information, so we need to store it beforehand).

Author:
    Omar Inverso

Changes:
	2020.03.24 (CSeq 2.0)
    2018.11.08 [SV-COMP 2019] [SV-COMP 2020]
    2018.11.08  new output parameter for the program's entry coords
    2018.10.20  moved atomic section well-nestedness check to workarounds module
    2015.07.02  merged with errorlabel-0.0-2015.06.25
    2015.06.25  forked from preinstrumenter-0.0-2015.06.25 module

"""
import core.module
import pycparser.c_ast


class functiontracker(core.module.Translator):
	currentfunctionname = ''
	inputcoordstofunctions = {}   # map from line numbers to function identifiers
	entrypoint = None

	UnaryOpParamList = []   # add by ql


	def init(self):
		self.outputparam('coordstofunctions')
		self.outputparam('entry')   # the program's entry point (i.g. 1st line of main() functiomn)


	def loadfromstring(self, string, env):
		super(self.__class__,self).loadfromstring(string, env)
		self.setoutputparam('coordstofunctions', self.inputcoordstofunctions)
		self.setoutputparam('entry', self.entrypoint)


	def visit(self,node):
		if hasattr(node, 'coord') and self.currentinputlineno!=0 and self.currentfunctionname!='':
			#print "function %s, coords: %s" % (self.currentfunctionname,self.currentinputlineno)
			#print "function %s, origincoords: %s" % (self.currentfunctionname,self._mapbacklineno(self.currentinputlineno))
			self.inputcoordstofunctions[self._mapbacklineno(self.currentinputlineno)] = self.currentfunctionname

		if hasattr(node, 'name'):
			if node.name == 'main':
				#print "FOUND!!!!!! line %s type:%s" % (self._mapbacklineno(self.currentinputlineno),type(node))
				self.entrypoint  = self._mapbacklineno(self.currentinputlineno)

		s = super(self.__class__,self).visit(node)
		return s


	def visit_FuncDef(self,n):
		self.currentfunctionname = n.decl.name
		s = super(self.__class__, self).visit_FuncDef(n)
		self.currentfunctionname = ''

		return s



	def visit_FuncCall(self, n):  # add by ql  
		self.UnaryOpParamList = []

		fref = self._parenthesize_unless_simple(n.name)
		args = self.visit(n.args)		

		s = ''
		if self.UnaryOpParamList:					
			for UnaryOpParam in self.UnaryOpParamList:
				s += UnaryOpParam + ';\n'
			s = s.strip(';\n')
			# print('111')
			# print(s)		
			return fref + '(' + args + ');\n' + s # 应该考虑函数调用可能在if条件里 赋值右边等情况
		else:
			return fref + '(' + args + ')' 

	def visit_ExprList(self, n): # add by ql
		visited_subexprs = []
		for expr in n.exprs:
			subexpr = self._visit_expr(expr)

			if type(expr) == pycparser.c_ast.UnaryOp and expr.op in ['p++','p--']:
				self.UnaryOpParamList.append(subexpr)
				subexpr = self._parenthesize_unless_simple(expr.expr)

			visited_subexprs.append(subexpr)

		# print(visited_subexprs)

		return ', '.join(visited_subexprs)

