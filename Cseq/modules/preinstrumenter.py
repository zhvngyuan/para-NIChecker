#coding=utf-8

""" CSeq Program Analysis Framework
    pre-instrumentation module

    - goto ERROR; ---> assert(0);
    - ERROR :;    ----> assert(0);

Author:
    Omar Inverso

Changes:
	2020.04.10  removed everything except error labels
    2020.03.25 (CSeq 2.0)
    2019.11.15  using __VERIFIER_xyz() primitives rather than __CSEQ_xyz()
    2019.11.15  no longer mapping from pthread_xyz to __cseq_xyz
    2018.10.20  no longer translating function calls to malloc()
    2018.10.20  no longer using core.common for mapping pthread_xyz ids
    2016.11.22  bugfix: false warning with pthread_t_ name
    2015.10.19  bugfix: parsing struct
    2015.07.02  merged with errorlabel-0.0-2015.06.25
    2015.06.25  first version

To do:
#coding=utf-8

  - merge with instrumenter module?

"""
import core.module
import pycparser.c_ast
from pycparserext.ext_c_parser import FuncDeclExt

class preinstrumenter(core.module.Translator):
	__errorlabel = ''

	funcHead = [] # add by ql
	first_func_name = True  # add by ql
	visitingFuncCallOrAssignment = False # 处理的函数指针 替换只限于调用语句和赋值语句 其他语句里含有指针调用不处理
	#_ids = []  # add by ql
	#_tmpvarcnt = 0 # add by ql

	def init(self):
		self.inputparam('sv-comp', 'SV-COMP2021 mode', '', default=False, optional=True)
		self.inputparam('error-label', 'label for reachability check', 'l', 'ERROR', False)


	def loadfromstring(self, string, env):
		self.svcomp = True if self.getinputparam('sv-comp') is not None else False

		if self.svcomp: self.__errorlabel = ''


		self.__errorlabel = self.getinputparam('error-label')
		super(self.__class__, self).loadfromstring(string, env)

		'''
		print(self.Parser.var)
		print(self.Parser.funcDecl)
		print(self.Parser.varNames)
		print(self.Parser.funcParams)
		print(self.Parser.funcBlockIn)
		print(self.Parser.funcBlockOut)
		'''

	def visit_Compound(self, n): # add   
	
		s = self._make_indent() + '{\n'
		self.indent_level += 2
		if n.block_items:

			for stmt in n.block_items:	
				if type(stmt) in (pycparser.c_ast.FuncCall, pycparser.c_ast.Assignment):
					self.visitingFuncCallOrAssignment = True
					s += ''.join(self._generate_stmt(stmt))
					self.visitingFuncCallOrAssignment = False
				else:

					s += ''.join(self._generate_stmt(stmt))

		self.indent_level -= 2
		s += self._make_indent() + '}\n'
		return s

	def visit_Decl(self, n, no_type=False):    # add by ql 
		# no_type is used when a Decl is part of a DeclList, where the type is
		# explicitly only for the first declaration in a list.
		#
		s = n.name if no_type else self._generate_decl(n)
		if n.bitsize: s += ' : ' + self.visit(n.bitsize)
		if n.init:
			s += ' = ' + self._visit_expr(n.init)

		if type(n.type) == FuncDeclExt: # 函数定义
			self.funcHead.append(n)

		# print('preinstrumenter.visit_Decl: '+ s + ' type type:' + str(type(n.type)))

		return s


	def is_function_pointer(self, n): # 原型来自lazycseq3.0 的racedetector
		
		fref = self._parenthesize_unless_simple(n.name)
		
		v = fref
		t = self.Parser.ispointer(self.blockid,v) # 特殊情况 用数组名去调用函数？或者用blockdefid()查找其类型声明	
		return t

	def is_funcPointerNameEqualsNode(self,fref,func): # 用来判断函数指针名指向的函数类型是否和node定义的函数相同
		b = self.blockid
		v = fref
		c = self.Parser.blockdefid(b,v)		

		if c:
			
			#print(self.Parser.var[c,v])
			#print('\n')
		
			#print(self.Parser.var[c,v].type.quals)
			#print(self.visit(self.Parser.var[c,v].type.type))						
			#print('\n')

			'''
			print('function_pointer arg: ' + self.visit(self.Parser.var[c,v].type.type.args))				
			print('\n')

			print('function_pointer type: ' + self.visit(self.Parser.var[c,v].type.type.type))				
			print('\n')

			print('function_pointer attribute: ' + self.visit(self.Parser.var[c,v].type.type.attributes))			
			print('\n')
			#print(self.Parser.var[c,v].type.type.asm)
			'''

			function_pointer_type = self.visit(self.Parser.var[c,v].type.type.type)
			if type(self.Parser.var[c,v].type.type.type) == pycparser.c_ast.PtrDecl:
				function_pointer_type += ' *'
			#print(function_pointer_type)

			function_pointer_params = []
			if self.Parser.var[c,v].type.type.args:
				for param in self.Parser.var[c,v].type.type.args.params:
					param_type = self.visit(param.type)
					if type(param.type) ==  pycparser.c_ast.PtrDecl:
						param_type += ' *'
					function_pointer_params.append(param_type) 
				#print(function_pointer_params)


			'''
			print(type(func))
			print(type(func.type))

			print(type(func.type.args))
			print('  ' + str(type(func.type.args.params[0])))
			print('    ' + str(type(func.type.args.params[0].type)))
			print('    ' + self.visit(func.type.args.params[0].type))
			# print('      ' + str(type(func.type.args.params[0].type)))

			print(type(func.type.type))
			print(type(func.type.attributes))
			print('\n')
			
			#print(func.type.children())
			#print(self.visit(func.type))
			print('arg: ' + self.visit(func.type.args))
			print('type: ' + self.visit(func.type.type))
			print('attribute: ' + self.visit(func.type.attributes))
			'''

			func_type = self.visit(func.type.type)
			if type(func.type.type) == pycparser.c_ast.PtrDecl:
				func_type += ' *'
			#print(func_type)

			func_params = []
			if func.type.args:	
				for param in func.type.args.params:
					# 剔除 main ?
					param_type = self.visit(param.type)
					if type(param.type) ==  pycparser.c_ast.PtrDecl:
						param_type += ' *'
					func_params.append(param_type) 
				#print(func_params)

			if func_type == function_pointer_type and func_params == function_pointer_params:
				# print("this is a possible func: " + func.name)
				return True

		return False


    # add by ql 处理函数指针的使用  ptr();  -->  func();
	def visit_FuncCall(self, n):
		fref = self._parenthesize_unless_simple(n.name)
		# print('preinstrumenter.visit_FuncCall ' + fref + ' ' + self.blockid)
		# print(n.args.exprs)
		'''
		i = 1		
		for arg in n.args.exprs:
			print('arg %s:'%i + self.visit(arg))
			i += 1
		'''

		if self.is_function_pointer(n) and self.visitingFuncCallOrAssignment:   # fref == 'ptr_func1'
			stmt = ''
			# print('find function_pointer ' + fref)

			for func in self.funcHead:
				if self.is_funcPointerNameEqualsNode(fref,func):

					if self.first_func_name:
						self.first_func_name = False

						stmt += 'if(' + fref + ' == ' + func.name + '){\n'
						stmt += func.name + '(' + self.visit(n.args) + ');' + '\n'
						stmt += '}\n'
					else:
						stmt += 'else if(' + fref + ' == ' + func.name + '){\n'
						stmt += func.name + '(' + self.visit(n.args) + ');' + '\n'
						stmt += '}\n'

			self.first_func_name = True	
			return stmt 


		return fref + '(' + self.visit(n.args) + ')'


	# add by ql 处理函数指针的使用  m = ptr();  -->  m = func();
	def visit_Assignment(self, n):


		if type(n.rvalue) == pycparser.c_ast.FuncCall:
			# print(n.rvalue.name)

			if self.is_function_pointer(n.rvalue) and self.visitingFuncCallOrAssignment: 
				fref = self._parenthesize_unless_simple(n.rvalue.name)
				leftAndOp = '%s %s ' %(self.visit(n.lvalue), n.op)

				stmt = ''
				# print('find function_pointer ' + fref)

				for func in self.funcHead:
					if self.is_funcPointerNameEqualsNode(fref,func):

						if self.first_func_name:
							self.first_func_name = False

							stmt += 'if(' + fref + ' == ' + func.name + '){\n'
							stmt += leftAndOp + func.name + '(' + self.visit(n.rvalue.args) + ');' + '\n'
							stmt += '}\n'
						else:
							stmt += 'else if(' + fref + ' == ' + func.name + '){\n'
							stmt += leftAndOp + func.name + '(' + self.visit(n.rvalue.args) + ');' + '\n'
							stmt += '}\n'

				self.first_func_name = True	

				return stmt 

		rval_str = self._parenthesize_if(
							n.rvalue,
							lambda n: isinstance(n, pycparser.c_ast.Assignment))

		return '%s %s %s' % (self.visit(n.lvalue), n.op, rval_str)




	'''
	def visit_Assignment_name(self, n): # add by ql  递归地访问BinaryOp对象 得到其每个数据项
		if type(n) != pycparser.c_ast.BinaryOp:
			self.var.append(self.visit(n))

			v = self.visit(n)
			t = self.Parser.buildtype(self.blockid,v) # 同constants的179行
			if t:  # if t.endswith(v) 
				t = t[:t.rfind(v)]
			else:
				self.warn("storing temporary expression for '%s' as 'int'" % (t))
				t = 'int'  # TODO (but might still work fine for pointers &co.)

			self.ret += ' %s __cs_temporary_%s = 0; __cs_temporary_%s = %s; \n' % (t,self._tmpvarcnt,self._tmpvarcnt,v)
			self._tmpvarcnt += 1

			return

		self.visit_Assignment_name(n.left)
		self.var.append(n.op)
		self.ops.append(n.op)
		self.visit_Assignment_name(n.right)

		
	def visit_Assignment(self, n):# add by ql 处理赋值号右边的多元表达式

		oldids = self._ids
		rids = []

		self._ids = []
		rval_str = self._parenthesize_if(n.rvalue, lambda n: isinstance(n, pycparser.c_ast.Assignment))
		rids = self._ids
		print(rids)


		# lval_str = self.visit(n.lvalue)

		if len(rids) > 1 and n.op == '=':  # 等式右边含有一个以上的全局变量
			print(rval_str)
			#print(type(n.rvalue))
			#print(type(n.rvalue.left))
			#print(type(n.rvalue.right))
			lval_str = self.visit(n.lvalue)
			self.var = []
			self.ops = []
			self.ret = ''	

			if type(n.rvalue) == pycparser.c_ast.BinaryOp: # 右边必须是多个全局变量的Binary类型  globalVar = globalVar + globalVar * globalVar

				self.visit_Assignment_name(n.rvalue)
				self.ret += '%s %s %s ' %(lval_str, n.op, '__cs_temporary_0')
				for i in range(self._tmpvarcnt-1):
					self.ret += '%s %s ' %(self.ops[i], '__cs_temporary_%s' % str(i+1))
				self.ret += ';'

				print(self.var)
				self._tmpvarcnt = 0
				return self.ret

		
		lval_str = self.visit(n.lvalue)
		ret = '%s %s (%s)' % (lval_str, n.op, rval_str)

		return ret
	
	def visit_If(self, n): # add by ql 处理条件有两个全局变量的读  if ((globalVar > 0) && (globalVar < 10))
		
		oldids = self._ids
		rids = []

		self._ids = []
		self.visit(n.cond)
		rids = self._ids
		print(rids)

		if len(rids) > 1:
			self.var = []
			self.ops = []
			self.ret = ''	

			self.visit_Assignment_name(n.cond)
			self.ret += 'if ('

			self.ret += '%s ' %('__cs_temporary_0')
			for i in range(self._tmpvarcnt-1):
				self.ret += '%s %s ' %(self.ops[i], '__cs_temporary_%s' % str(i+1))

			print(self.var)
			self._tmpvarcnt = 0

			self.ret += ')\n'
			self.ret += self._generate_stmt(n.iftrue, add_indent=True)
			if n.iffalse:
				self.ret += self._make_indent() + 'else\n'
				self.ret += self._generate_stmt(n.iffalse, add_indent=True)

			return self.ret


		s = 'if ('
		if n.cond: s += self.visit(n.cond)
		s += ')\n'
		s += self._generate_stmt(n.iftrue, add_indent=True)
		if n.iffalse:
			s += self._make_indent() + 'else\n'
			s += self._generate_stmt(n.iffalse, add_indent=True)


		return s
	
	def visit_ID(self, n): # add by ql
		
		if self.Parser.isglobal(self.blockid,n.name): 
			self._ids.append(n.name)
		
		return n.name
	'''

	def visit_Goto(self, n):
		if n.name == self.__errorlabel: return '__VERIFIER_error();' #return '__VERIFIER_assert(0);'
		else: return 'goto ' + n.name + ';'


	def visit_Label(self, n):
		if n.name == self.__errorlabel: return '__VERIFIER_error();' #return '__VERIFIER_assert(0);'
		else: return n.name + ':\n' + self._generate_stmt(n.stmt)


	'''
	def visit_FuncCall(self, n):
		fref = self._parenthesize_unless_simple(n.name)
		args = self.visit(n.args)

		#if fref in self.namesmapping: fref = self.namesmapping[fref]
		#elif fref.startswith('__VERIFIER_atomic_'): fref = '__CSEQ_atomic_'+fref[18:]

		#if fref in self.changeID: fref = self.changeID[fref]
		#if fref == 'malloc':

		return fref + '(' + args + ')'


	def visit_FuncDef(self, n):
		decl = self.visit(n.decl)

		self.indent_level = 0
		body = self.visit(n.body)


		if n.param_decls:
			knrdecls = ';\n'.join(self.visit(p) for p in n.param_decls)
			return decl + '\n' + knrdecls + ';\n' + body + '\n'
		else:
			return decl + '\n' + body + '\n'


	def visit_Decl(self, n, no_type=False):
		#print("declaration [%s] fspec:[%s] nstor:[%s] type:[%s]" % (s,(' '.join(n.funcspec) + ' '),(' '.join(n.storage) + ' '), self._generate_type(n.type)))
		#print("stack: %s\n" % (self.stack))

		# no_type is used when a Decl is part of a DeclList, where the type is
		# explicitly only for the first delaration in a list.
		#
		s = n.name if no_type else self._generate_decl(n)

		#if n.name and n.name.startswith('__VERIFIER_atomic_'):
		#    s = s.replace('__VERIFIER_atomic_', '__CSEQ_atomic_', 1)

		if n.bitsize: s += ' : ' + self.visit(n.bitsize)
		if n.init:
			if isinstance(n.init, pycparser.c_ast.InitList):
				s += ' = {' + self.visit(n.init) + '}'
			elif isinstance(n.init, pycparser.c_ast.ExprList):
				s += ' = (' + self.visit(n.init) + ')'
			else:
				s += ' = ' + self.visit(n.init)

		return s
	'''




