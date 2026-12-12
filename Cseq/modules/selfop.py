#coding=utf-8

""" CSeq Program Analysis Framework
"""

import inspect, os, sys, getopt, time
import pycparserext.ext_c_parser, pycparser.c_ast, pycparserext.ext_c_generator
import core.module, core.parser, core.utils


class selfop(core.module.Translator):
	

	visitingUnaryOpStmt = False


	def visit_Compound(self, n):
		s = self._make_indent() + '{\n'
		self.indent_level += 1

		if n.block_items:

			for stmt in n.block_items:
				if type(stmt) == pycparser.c_ast.UnaryOp: # add by ql 
					self.visitingUnaryOpStmt = True

				k = self._generate_stmt(stmt)

				if type(stmt) == pycparser.c_ast.UnaryOp: # add by ql 
					self.visitingUnaryOpStmt = False
		
				s +=k
		self.indent_level -= 1
		s += self._make_indent() + '}\n'

		return s



	# add by ql   p++  ----->  p = p + 1  只对单独语句其作用  其他情况：函数参数  if条件  for自增  等号右边 
	def visit_UnaryOp(self, n):

		operand = self._parenthesize_unless_simple(n.expr)
		if n.op == 'p++':
			if self.visitingUnaryOpStmt:
				return '%s = %s + 1' % (operand, operand)
			else:
				return '%s++' % operand
			
		elif n.op == 'p--':
			if self.visitingUnaryOpStmt:
				return '%s = %s - 1' % (operand, operand)
			else:
				return '%s--' % operand

		elif n.op == 'sizeof':
			# Always parenthesize the argument of sizeof since it can be
			# a name.
			return 'sizeof(%s)' % self.visit(n.expr)
		else:
			return '%s%s' % (n.op, operand)


	# add by ql   a+=2 ----->  a = a + 2
	
	def visit_Assignment(self, n):

		rval_str = self._parenthesize_if(n.rvalue, lambda n: isinstance(n, pycparser.c_ast.Assignment))

		left = self.visit(n.lvalue)

		if n.op in ['+=', '-=', '*=' , '/=']:
			
			if n.op == '+=':
				return '%s = %s + %s' %(left, left ,rval_str)

			if n.op == '-=':
				return '%s = %s - %s' %(left, left ,rval_str)

			if n.op == '*=':
				return '%s = %s * %s' %(left, left ,rval_str)

			if n.op == '/=':
				return '%s = %s / %s' %(left, left ,rval_str)

		
		return '%s %s %s' % (left, n.op, rval_str)
	