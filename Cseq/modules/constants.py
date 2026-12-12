#coding=utf-8

""" CSeq Program Analysis Framework
    concurrency-aware constant propagation module

Transformation 1 (binary operations, including nested expressions):
e.g. 4 + 3*2  --->  10

Transformation 2:
Simple workaround for expressions that contains global (and thus potentially shared) variables

Author:
    Omar Inverso

Changes:
    2020.03.25 (CSeq 2.0)
    2019.11.27 [SV-COMP 2020] this module uses the new symbol table in Parser()
    2019.11.27  evaluation of sizeof() (only 32-bit architecture for now)
    2019.11.20 (CSeq 1.9 pycparserext)
    2019.11.20  statement expression workaround to avoid breaking the syntax
    2019.11.16  moved internal parser to pycparserext
    2019.11.15  using __VERIFIER_xyz() primitives rather than __CSEQ_xyz()
    2018.10.28  merged binaryop handling from [ICCPS 2018] constantfolding module
    2018.05.26  handling integer division (when possible) and multiplication
    2017.07.21  started from scratch
    2015.11.07 (CSeq 1.0) [SV-COMP 2016]
    2014.12.24 (CSeq 1.0beta)
    2014.12.09  further code refactory to match the new organisation of the CSeq framework
    2014.10.26 (CSeq Lazy-0.6,newseq-0.6a,newseq-0.6c) [SV-COMP 2015]
    2014.10.26  removed dead/commented-out/obsolete code
    2014.10.15  removed visit() and moved visit call-stack handling to module class (module.py)
    2014.03.14 (CSeq Lazy-0.4)
    2014.03.14  further code refactory to match module.Module class interface
    2014.02.25 (CSeq Lazy-0.2) switched to module.Module base class for modules

To do:
  - urgent: need full code review
  - urgent: need to move transformation 2 (non-atomicity of binary operations)
            of the sequentialisation stage.
  - only works on integer constants
  - transformation 2 uses int for temporary variables
  - transformation 2 only considers binary operations on the RHS

"""
import pycparserext.ext_c_parser, pycparser.c_ast, pycparserext.ext_c_generator
import core.module, core.parser, core.utils
import re
import pickle
import os


def _modefile_path():
	base_dir = os.path.dirname(os.path.abspath(__file__))
	return os.path.join(base_dir, 'data', 'modefile')


def _origin_tag():
	task_id = os.environ.get('NICHECKER_PARALLEL_TASK_ID', '').strip()
	if task_id == 'BOOTSTRAP':
		return 'BOOTSTRAP'
	if task_id:
		return 'WORKER:%s' % task_id
	return 'SERIAL'

#class MyParser(pycparserext.ext_c_generator.GnuCGenerator):
#	def __init__(self):
#		self.__considervar = ''
#		self.__hasConsidervar = False
#		self.indent_level = 0
#
#	def setConsidervar(self, string):
#		self.__considervar = string
#
#	def getHasConsidervar(self):
#		return self.__hasConsidervar
#
#	def setHasConsidervar(self, value):
#		self.__hasConsidervar = value
#
#	def visit(self, node):
#		method = 'visit_' + node.__class__.__name__
#		ret = getattr(self, method, self.generic_visit)(node)
#		if ret == self.__considervar:
#			self.__hasConsidervar = True
#		return ret


class constants(core.module.Translator):
	deeppropagation = False    # evaluate sizeof (experimental)
	visitingfunction = False   # true while vising a function definition
	visitingcompound = False   # true while visiting a compound

	_tmpvarcnt = 0
	__globalMemoryAccessed = False
	__currentFunction = ''
	__atomicSection = False

	_ids = []   # list of variables potentially accessing the global memory
	globalVarSet = []  # add by ql  用来存储visit过程中的全局变量
	visit_flag = False # add by ql 用来标志visit_ID的访问
	visitingAssignment = False
	visitingIf = False
	visitingArrayRef = False
	visitingStructRef = False

	def init(self):
		self.inputparam('deep-propagation', 'deep constant folding and propagation (exp)', '', default=None, optional=True)


	def loadfromstring(self, string, env):
		self.deeppropagation = True if self.getinputparam('deep-propagation') is not None else False

		# 获得需要检测全局变量 在分语句时只把涉及该全局变量的语句分开
		self.readdict = {}
		modefile_path = _modefile_path()
		if getattr(env, 'debug', False):
			print("[modefile-read] origin=%s module=constants func=loadfromstring cwd=%s __file__=%s path=%s exists=%s workspace=%s" % (
				_origin_tag(), os.getcwd(), __file__, modefile_path, os.path.exists(modefile_path),
				os.environ.get('NICHECKER_PARALLEL_WORKSPACE', '')))
		with open(modefile_path,'rb') as modefile:
			self.readdict = pickle.load(modefile)
		if self.readdict['mode'] in ['rww', 'wwr', 'rwr', 'wrw']:

			# self.mode = self.readdict['mode']
			# self.type = self.readdict['type']
			self.variable = self.readdict['globalVariable']

			# print("c_generator.func_loadfromstring:print dic")
			# print(self.readdict)
			# 如果是数组 则取出数组名和下标
			if self.variable.find('[') != -1:
				temp = self.variable
				self.variable = temp[:temp.find('[')]
				# self.index = temp[temp.find('[')+1:temp.find(']')]
			
		else:
			self.variable = ''

		a = super(self.__class__, self).loadfromstring(string, env)
		#print  ("VARS: %s" % self.Parser.var)
		#print  ("STRUCTS: %s" % self.Parser.struct)
		#print  ("UNIONS: %s" % self.Parser.union)
		#print  ("TYPES: %s\n\n" % self.Parser.type)


	#def visit_Decl(self,n, no_type=False):
		'''
		f = s = t = q = i = ''

		a = super(self.__class__,self).visit_Decl(n,no_type)
		t1 = super(self.__class__,self)._generate_type(n.type)
		t2 = super(self.__class__,self).visit(n.type)

		print("NEW DECLARATION: [%s]" % a)

		if n.funcspec: f = ' '.join(n.funcspec) + ' '
		if n.storage: s += ' '.join(n.storage) + ' '
		if n.quals: q += ' '.join(n.quals)
		if n.init: i = super(self.__class__,self).visit(n.init)

		print("  FUNCSPEC: [%s] " %f)
		print("  STORAGE:  [%s] " %s)
		print("  QUALS:    [%s] " %q)
		print("  TYPE 1:   [%s] " %t1)
		print("  TYPE 2:   [%s] " %t2)
		print("  INIT:     [%s] " %i)
 

		return super(self.__class__, self).visit_Decl(n,no_type)
		'''


	def visit_FuncDef(self, n):
		self.__currentFunction = n.decl.name
		decl = self.visit(n.decl)

		self.__atomicSection = False
		if n.decl.name.startswith("__VERIFIER_atomic_"):
			self.__atomicSection = True

		self.indent_level = 0

		self._tmpvarcnt = 0  # add by ql
		body = self.visit(n.body)

		self.__currentFunction = ''

		if n.param_decls:
			knrdecls = ';\n'.join(self.visit(p) for p in n.param_decls)
			return decl + '\n' + knrdecls + ';\n' + body + '\n'
		else:
			return decl + '\n' + body + '\n'


	def visit_Assignment_name(self, n): # add by ql  递归地访问BinaryOp对象 得到其每个数据项
		# print(type(n))

		if type(n) != pycparser.c_ast.BinaryOp:

			self.tmpDic = {}
			self.visit_flag = True

			v = self.visit(n)

			self.visit_flag = False

			'''
			t = self.Parser.buildtype(self.blockid,v) # 		
			if t.endswith(v):  # if t 
				t = t[:t.rfind(v)]
				self.newStmt +='__cs_temporary_%s' %self._tmpvarcnt

				self.ret += ' %s __cs_temporary_%s = 0; __cs_temporary_%s = %s; \n' % (t,self._tmpvarcnt,self._tmpvarcnt,v)
				self._tmpvarcnt += 1

			else:
				self.newStmt +=self.visit(n)
			'''

			for tmp in self.tmpDic:			
				v = v.replace(self.tmpDic[tmp], tmp)

			self.newStmt += v

			return

		# print(self.visit(n.left))
		# print(self.visit(n.right))

		self.visit_Assignment_name(n.left)		
		self.newStmt += n.op
		self.visit_Assignment_name(n.right)


	def visit_Assignment(self, n):
		# The original code below breaking statement expressions?!
		#rval_str = self._parenthesize_if(n.rvalue,lambda n: isinstance(n, pycparser.c_ast.Assignment))
		#return '%s %s %s' % (self.visit(n.lvalue), n.op, rval_str)

		oldids = self._ids
		lids = []
		rids = []

		self._ids = []
		self.visitingAssignment = True
		lval_str = self.visit(n.lvalue)
		self.visitingAssignment = False
		lids = self._ids

		self._ids = []
		self.globalVarSet = []
		self.visitingAssignment = True
		rval_str = self._parenthesize_if(n.rvalue, lambda n: isinstance(n, pycparser.c_ast.Assignment))
		self.visitingAssignment = False
		rids = self._ids
		
		# print('constants.func_visit_Assignment:print assignment right global variable')
		# print(rids)
		
		# print('%s %s %s' % (lval_str, n.op, rval_str))

		# 处理赋值号右边有一个以上的全局变量	且要求是至少一个全局变量出现两次	
		if len(rids) > 1 and len(self.globalVarSet) < len(rids) and n.op == '=':  
			
			#print(type(n.rvalue))
			#print(type(n.rvalue.left))
			#print(type(n.rvalue.right))
			self.newStmt = ''
			self.ret = ''	

			if type(n.rvalue) == pycparser.c_ast.BinaryOp: # 右边必须是多个全局变量的Binary类型  globalVar = globalVar + globalVar * globalVar
				'''
				print('constants.func_visit_Assignment:assignment right have 2+ global vars')
				print(rval_str)
				print(rids)
				'''
				# print('constants.visit_Assignment:print assignment')
				# print('%s %s %s'%(lval_str, n.op, rval_str))

				self.visit_Assignment_name(n.rvalue)

				self.ret += '%s %s %s ' %(lval_str, n.op, self.newStmt)							
								
				rids = []  # 若处理了赋值号右边 则不需要再处理赋值号左右含有同一个全局变量
				return self.ret


		# 处理赋值号左右含有同一个全局变量   
		commonids = [value for value in lids if value in rids]
		# print(commonids)

		# TODO still wrongly detecting that
		#      the b in a.b and
		#      the b at the right of the assignment are the same identifier
		#     (a weird way of over-approximating..)
		if len(commonids) > 0 and n.op == '=':    # TODO handle +=, ...
			v = commonids[0] 

			if type(self.stacknodes[-2]) == pycparser.c_ast.Assignment:
				self.warn("nested assignment statements involving potentially unsafe memory accesses")
			elif self.Parser.isglobal(self.blockid, v) and v == self.variable:		# 得是待测全局变量才分开
				 

				#self.warn("!!!! %s %s (%s)" % (lval_str, n.op, rval_str))
				#self.warn("!!!! left:[%s] right:[%s] common:[%s]" % (lids,rids,commonids))
				

				# a=a+1  a[i]=a[i]+1  a[i].mode=a[i].mode+1

				t = self.Parser.buildtype(self.blockid,v)
				if t.endswith(v): t = t[:t.rfind(v)]
				else:
					self.warn("storing temporary expression for '%s' as 'int'" % (t))
					t = 'int'  # TODO (but might still work fine for pointers &co.)
					
						
				# Declare a temporary variable for this statement
				semicolon = ';'  # TODO only when visiting a labelled statement
				ret = '' # semicolon  去掉多余的； add by ql
				ret += ' %s __cs_temporary_%s = 0; __cs_temporary_%s = %s; ' % (t,self._tmpvarcnt,self._tmpvarcnt,rval_str)
				ret += '%s %s %s' % (lval_str, n.op, '__cs_temporary_%s' % self._tmpvarcnt)
				
				self._tmpvarcnt += 1

				#self.warn("[[[ %s ]]]\n\n\n" % ret)
				
				'''
				print('constants.func_visit_Assignment:find left right have same Id')
				print('%s %s (%s)' % (lval_str, n.op, rval_str))
				'''
				return ret

		ret = '%s %s (%s)' % (lval_str, n.op, rval_str)

		return ret


	def visit_If(self, n): # add by ql 处理条件有两个全局变量的读  if ((globalVar > 0) && (globalVar < 10))
		
		oldids = self._ids
		ids = []

		self._ids = []
		self.globalVarSet = []
		self.visitingIf = True
		self.visit(n.cond)
		self.visitingIf = False
		ids = self._ids
		# print(ids)

		# 要求是至少一个全局变量出现两次
		if len(ids) > 1 and len(self.globalVarSet) < len(ids):
			'''
			print("constants.func_visit_If:if cond have 2+ global vars")
			print(self.visit(n.cond))	
			'''
			self.newStmt = ''			
			self.ret = ''	

			self.visit_Assignment_name(n.cond)

			self.ret += 'if ('
			self.ret += self.newStmt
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


	def visit_Compound(self, n):
		old = self.visitingcompound
		self.visitingcompound = True

		s = super(self.__class__, self).visit_Compound(n)

		self.visitingcompound = old

		return s


	def visit_ArrayRef(self, n): # add by ql

		if (self.visitingAssignment or self.visitingIf) and not self.visitingStructRef:
			self.visitingArrayRef = True

			arrref = self._parenthesize_unless_simple(n.name)
			sub = self.visit(n.subscript)	
			retval = arrref + '[' + sub + ']'

			if self.Parser.isglobal(self.blockid,arrref):
				self._ids.append(retval)
				if retval not in self.globalVarSet:
					self.globalVarSet.append(retval)
			
			self.visitingArrayRef = False

			return retval


		arrref = self._parenthesize_unless_simple(n.name)
		return arrref + '[' + self.visit(n.subscript) + ']'


	def visit_StructRef(self, n): # add by ql
		
		if self.visitingAssignment or self.visitingIf:
			self.visitingStructRef = True

			sref = self._parenthesize_unless_simple(n.name)
			field = self.visit(n.field)
			retval = sref + n.type + field

			if type(n.name) == pycparser.c_ast.ArrayRef:  # a[i].mode
				arrayName = self._parenthesize_unless_simple(n.name.name)
				
				if self.Parser.isglobal(self.blockid,arrayName):
					self._ids.append(retval)
					if retval not in self.globalVarSet:
						self.globalVarSet.append(retval)
			else: 										# a.mode

				if self.Parser.isglobal(self.blockid,sref):
					self._ids.append(retval)
					if retval not in self.globalVarSet:
						self.globalVarSet.append(retval)

			self.visitingStructRef = False
			return retval


		sref = self._parenthesize_unless_simple(n.name)
		return sref + n.type + self.visit(n.field)


	def visit_ID(self, n):
		## Find the block (if any) where n was declared.
		#scope = self._blockdefid(self.blockid,n.name)
		#ptr = self._ispointer(self.blockid,n.name)
		#
		#if scope and ptr:
		#	a = self.Parser._generate_type(self.Parser.var[scope,n.name].type)
		#	self.warn("visiting id [%s,%s] scope:[%s] type:[%s] pointer:[%s]" % (self.blockid,n.name,scope,a,ptr))

		# If this ID corresponds either to a global variable,
		# or to a pointer...
		#
		'''
		if self.Parser.isglobal(self.blockid,n.name):
			print('find global variable')
			print(n.name)
		'''

		if self.visit_flag:
			# print(n.name)
			# if self.Parser.isglobal(self.blockid,n.name):

			v = n.name

			'''
			print('constants.visit_ID: %s' %v)
			print(self.blockid)
			
			b = self.Parser.blockdefid(self.blockid,v)
			bType = self.Parser._generate_type(self.Parser.var[b,v].type)
			print(type(self.Parser.var[b,v].type))			
			print(bType)
			'''

			declNode = self.Parser.decl(self.blockid, v)
			if declNode:
				# print(type(declNode.type))

				varType = self.visit(declNode.type)
				if type(declNode.type) == pycparser.c_ast.PtrDecl: # 如果定义的是指针类型需要加上 *				
					varType += ' *'
				elif type(declNode.type) == pycparser.c_ast.ArrayDecl: # 
					varType = self.visit(declNode.type.type) + ' *'

				if v == self.variable: 
					self.ret += ' %s __cs_temporary_%s; __cs_temporary_%s = %s; \n' % (varType,self._tmpvarcnt,self._tmpvarcnt,v)				

					self.tmpDic['__cs_temporary_%s'%self._tmpvarcnt] = v
					self._tmpvarcnt += 1
			

			''' 
			t = self.Parser.buildtype(self.blockid,v) # 				
			if t:
				t = t[:t.rfind(v)]

				self.ret += ' %s __cs_temporary_%s; __cs_temporary_%s = %s; \n' % (t,self._tmpvarcnt,self._tmpvarcnt,v)				

				self.tmpDic['__cs_temporary_%s'%self._tmpvarcnt] = v
				self._tmpvarcnt += 1
			'''
			return v

		if (self.visitingAssignment or self.visitingIf) and not self.visitingArrayRef and not self.visitingStructRef:

			if ((self.Parser.isglobal(self.blockid,n.name) or self.Parser.ispointer(self.blockid,n.name)) and not n.name.startswith('__cs_thread_local_')):
				# not self.visitingcompound and not self.visitingfunction and 对全局变量 只要同时出现在赋值左右两边 就分开成两条语句

				#self.warn("- - - - - id [%s,%s] potentially accessing global memory" % (self.blockid,n.name))
				#self.__globalMemoryAccessed = True
				'''
				print('constants.func_visit_ID:is global variable or pointer')
				print(n.name)
				'''
				self._ids.append(n.name)
				if n.name not in self.globalVarSet:
					self.globalVarSet.append(n.name)

		# For constants, replace their id with their actual value,
		# extracted from their declaration.
		m = self.Parser.decl(self.blockid,n.name)

		if m is not None and 'const' in m.quals and type(m.init) == pycparser.c_ast.Constant:
			return super(self.__class__,self).visit(m.init)


		return n.name


	def visit_FuncCall(self, n):
		self.visitingfunction = True

		fref = self._parenthesize_unless_simple(n.name)

		if fref == "__VERIFIER_atomic_begin": self.__atomicSection = True
		elif fref == "__VERIFIER_atomic_end": self.__atomicSection = False

		ret = fref + '(' + self.visit(n.args) + ')'

		self.visitingfunction = False

		return ret


	def visit_BinaryOp(self, n):
		lval_str = self._parenthesize_if(n.left, lambda d: not self._is_simple_node(d))
		rval_str = self._parenthesize_if(n.right, lambda d: not self._is_simple_node(d))

		# remove brackets enclosing constants (e.g. (1234) -> 1234)
		if lval_str.startswith('(') and lval_str.endswith(')') and self._isInteger(lval_str[1:-1]):
			lval_str = lval_str[1:-1]

		if rval_str.startswith('(') and rval_str.endswith(')') and self._isInteger(rval_str[1:-1]):
			rval_str = rval_str[1:-1]

		if self._isInteger(lval_str) and self._isInteger(rval_str):
			if n.op == '-': return str(int(lval_str) - int(rval_str))
			if n.op == '+': return str(int(lval_str) + int(rval_str))
			if n.op == '*': return str(int(lval_str) * int(rval_str))
			if n.op == '/' and (int(lval_str) % int(rval_str) == 0): return str(int(lval_str) / int(rval_str))

		return '%s %s %s' % (lval_str, n.op, rval_str)


	bytewidth = {}
	bytewidth['long'] = 4
	bytewidth['unsigned'] = 4
	bytewidth['signed'] = 4
	bytewidth['int'] = 4

	bytewidth['_Bool'] = 1
	bytewidth['char'] = 1
	bytewidth['short'] = 2
	bytewidth['long'] = 4
	bytewidth['long int'] = 4
	bytewidth['long long'] = 8
	bytewidth['float'] = 4
	bytewidth['double'] = 8
	bytewidth['*'] = 4

	def _simplify_type(self,typestring):
		if typestring.startswith('const '): typestring = typestring.replace('const ', '', 1)
		if typestring.startswith('unsigned '): typestring = typestring.replace('unsigned ', '', 1)
		if typestring.startswith('signed '): typestring = typestring.replace('signed ', '', 1)
		#if typestring.endswith(' *') and typestring.count('*') ==1: typestring = 'int'
		return typestring


	def visit_UnaryOp(self, n):
		operand = self._parenthesize_unless_simple(n.expr)
		if n.op == 'p++':
			return '%s++' % operand
		elif n.op == 'p--':
			return '%s--' % operand
		elif n.op == 'sizeof':
			# Always parenthesize the argument of sizeof since it can be a name.
			expr = self.visit(n.expr)


			#self.warn("-----> sizeof(%s)" % expr)
			a = None
			if self.deeppropagation: a = self._evaluate_sizeof(n.expr)

			if a:
				#self.warn("<----- %s\n\n" % a)
				self.debug("evaluating 'sizeof(%s)' to '%s'" % (expr,a))
				return '%s' % a
			else:
				#self.warn("not evaluating 'sizeof(%s)'" % (expr))
				#self.warn("<----- sizeof(%s)\n\n" % expr)
				return 'sizeof(%s)' % expr
		else:
			return '%s%s' % (n.op, operand)


	''' In order to achieve a deeper program simplification,
		evaluate sizeof().

		This is highly experimental.

		TODO: this assumes 32bits,
		      should add a parameter for 64bit byte width lookup tables for the basic datatypes.
	'''
	def _evaluate_sizeof(self, n, modifiers=[]):
		typ = type(n)
		name = n.name if hasattr(n,'name') else ''
		#print ("    visit? (%s,%s) typ:%s" % (self.blockid,name,typ))

		w = None

		if typ == pycparser.c_ast.ID:
			# e.g., sizeof(int)
			if n.name in self.bytewidth:
				w = self.bytewidth[n.name]
			# e.g., sizeof(varname) or sizeof(struct acjfdh)
			else:
				# need to check within the enclosing scopes too
				# TODO: the position of variables and their declaration within the scope is ignored!
				block = self.blockid

				while (block,n.name) not in self.Parser.var and block != '0':
					block = block[:block.rfind('.')]

				if (block,n.name) in self.Parser.var:
					w = self._evaluate_sizeof(self.Parser.var[block,n.name].type)
		elif typ == pycparser.c_ast.Typedef:
			w = self._evaluate_sizeof(n.type)
		elif typ == pycparser.c_ast.IdentifierType:
			t = ' '.join(n.names)
			t = self._simplify_type(t)

			if t in self.bytewidth:
				w = self.bytewidth[t]
			else:
				# typedef
				block = self.blockid

				while (block,t) not in self.Parser.type and block != '0':
					block = block[:block.rfind('.')]

				if (block,t) in self.Parser.type:
					t = self.Parser.type[block,t].type
					w = self._evaluate_sizeof(t)

		elif typ == pycparser.c_ast.Struct:
			block = self.blockid

			while (block,n.name) not in self.Parser.struct and block != '0':
				block = block[:block.rfind('.')]

			s = self.Parser.struct[block,n.name].decls

			cnt = 0

			if s is not None:
				for f in s:
					cnt += self._evaluate_sizeof(f)
			else:
				#print ("     none!")
				pass

			w = cnt
		elif typ == pycparser.c_ast.Union:
			block = self.blockid

			while (block,n.name) not in self.Parser.union and block != '0':
				block = block[:block.rfind('.')]

			s = self.Parser.union[block,n.name].decls

			cnt = 0

			if s is not None:
				for f in s:
					cnt = max(cnt,self._evaluate_sizeof(f))

			w = cnt
		elif typ == pycparser.c_ast.Decl:
			w = self._evaluate_sizeof(n.type)
		elif typ == pycparser.c_ast.TypeDecl:
			w = self._evaluate_sizeof(n.type)
		elif typ == pycparser.c_ast.Typename:
			w = self._evaluate_sizeof(n.type)
		elif typ == pycparser.c_ast.ArrayDecl:
			s = int(self.visit(n.dim))*self._evaluate_sizeof(n.type)
			w = s
		elif typ == pycparser.c_ast.PtrDecl:
			return self.bytewidth['*']
		elif typ == pycparser.c_ast.FuncDecl:
			self.debug("evaluation of sizeof not supported for type '%s'" % (typ))
			w = None
		else:
			self.debug("evaluation of sizeof not supported for type '%s'" % (typ))
			w = None

		#print ("    visit! (%s,%s) typ:%s  w:%s" % (self.blockid,name,typ,w))
		return w


	def _isInteger(self, s):
		if s[0] in ('-', '+'): return s[1:].isdigit()
		else: return s.isdigit()



	'''
	def _blockdefid(self,block,variable):
		b = block
		v = variable

		while (b,v) not in self.Parser.var and b != '0':
 			b = b[:b.rfind('.')]  # search within enclosing block

		if (b,v) in self.Parser.var and b == '0': # global variable
			return b

		if (b,v) in self.Parser.var and b != '0': # local variable
			return b

		# Then v is not a variable, e.g., may be a enum field, a function identifier, etc.
		#self.warn("unable to calculate scope for identifier '%s', block:%s" % (v,b))

		return None

	# Checks whether there is a global variable v visible from block b.
	def isglobal(self,b,v):
		return True if self.Parser.blockdefid(b,v) is '0' else False

	# Checks whether there is a pointer variable v visible from block b.
	def ispointer(self,b,v):
		c = self.Parser.blockdefid(b,v)

		if c:
			# no linemarks from core.Parser
			t = self.Parser._generate_type(self.Parser.var[c,v].type)
			return True if '*' in t else False

		return False  # not found anyway

	# Checks if there is variable v visible from block b, and
	# returns its type if so.
	def buildtype(self,b,v):
		c = self.Parser.blockdefid(b,v)

		if c:
			# no linemarks from core.Parser
			t = self.Parser._generate_type(self.Parser.var[c,v].type)
			return t

		return None  # not found
	'''



