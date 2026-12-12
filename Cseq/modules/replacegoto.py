#coding=utf-8

""" CSeq Program Analysis Framework
    replacegoto module



Author:
    ql

Changes:
    

Notes:
  

To do:
  

"""
import getopt, math, os, sys, shlex, signal, subprocess, time
import pycparser.c_parser, pycparser.c_ast, pycparser.c_generator
import core.module, core.parser, core.utils



class replacegoto(core.module.BasicModule):
	def init(self):
		pass
		'''
		self.inputparam('backend', 'backend', 'b', default='cbmc', optional=False)
		#######self.inputparam('contexts', 'execution contexts', 'r', None, False)
		self.inputparam('contexts', 'execution contexts (replaces --rounds)', 'c', None, optional=True)
		self.inputparam('unwind', 'loop unwind bound', 'u', '1', False)
		##### #### ##### self.inputparam('assume', 'analyse under assumptions', 'a', default='',optional=True)
		#self.inputparam('time', 'analysis time limit (in seconds)', 't', '3600000', False)
		#self.inputparam('savemap', 'save map ', '', default=False, optional=True)
		self.inputparam('cores', 'cores for parallel analysis (0 = auto)', 'c', '1', False)
		#self.inputparam('physical-cores', 'number of physical cores for parallel analysis (default = same as --cores)', 'p', default=0, optional=True)
		self.inputparam('no-simplify', 'no propositional simplification in the backend', '', default=False, optional=True)
		self.inputparam('reuse-dimacs', 're-use existing DIMACS formula for symbol lookup', '', default=False, optional=True)
		self.outputparam('extrargs')
		'''

	def loadfromstring(self, string, env):

		lines = string.split('\n')

		exitLabelDic = {} #key exit_loop_i  value tmain_task_0_i+1
		label = ''
		q = 0

		# 第一轮遍历 获得exit_loop_i 所在的label
		while q < len(lines): 
		    if lines[q].strip().startswith('//'):
		        q +=1
		        continue
		    if lines[q].strip().startswith('/*'):
		        while lines[q].strip().endswith('*/') == False:
		            q +=1
		        q +=1
		        continue

		    if lines[q].strip().find('//') != -1: #去掉该行后面的注释 因为可能导致函数搜索错误
		    	pass
		        # lines[q] = lines[q][:lines[q].find('//')]


		    if lines[q].find('IF(') != -1 and lines[q].find('//') != -1 and lines[q].find('IF(') > lines[q].find('//'): 
		    	q +=1
		        continue
		    if lines[q].find('__exit_loop_') != -1 and lines[q].find('//') != -1 and lines[q].find('__exit_loop_') > lines[q].find('//'): 
		    	q +=1
		        continue


		    if lines[q].find('IF(') != -1 and lines[q].find('#define') == -1:      
		    	
		    	if lines[q].find(':') != -1: #不用记录第一个label __exit_loop_不会在 
		    		label = lines[q].strip()
		    		label = label[:label.find(':')]
		    	else:
		   			label = 'first'
		   		
		    if lines[q].find('__exit_loop_') != -1 and lines[q].find('goto') == -1 :  
		    	key =  lines[q].strip()
		    	key = key[:key.find(':')] 
		        exitLabelDic[key] = label
		    
		    q +=1

		# print(exitLabelDic)
		#print(exitLabelDic)


		# 第二轮遍历 将goto exit_loop_i替换成 pc =  和 goto  替换num个
		q = 0 
		next_label = '' 
		thread_index = ''   
		#num = 11 * 10
		#count = 0
		while q < len(lines):
		    if lines[q].strip().startswith('//'):
		        q +=1
		        continue
		    if lines[q].strip().startswith('/*'):
		        while lines[q].strip().endswith('*/') == False:
		            q +=1
		        q +=1
		        continue

		    if lines[q].strip().find('//') != -1: #去掉该行后面的注释 因为可能导致函数搜索错误
		    	pass
		        # lines[q] = lines[q][:lines[q].find('//')]

		    if lines[q].find('IF(') != -1 and lines[q].find('//') != -1 and lines[q].find('IF(') > lines[q].find('//'): 
		    	q +=1
		        continue
		    if lines[q].find('goto __exit_loop_') != -1 and lines[q].find('//') != -1 and lines[q].find('goto __exit_loop_') > lines[q].find('//'): 
		    	q +=1
		        continue



		    if lines[q].find('IF(') != -1 and lines[q].find('#define') == -1:
		    	
		    	left = lines[q].find('(')
		    	right = lines[q].find(')')
		    	args = lines[q][left+1:right] # 1,0,tmain_task_0_1

		    	next_label = args[args.rfind(',')+1:] # tmain_task_0_1
		    	thread_index = args[:args.find(',')] # 1

		    if lines[q].find('goto __exit_loop_') != -1 :
		    	spaceNum = lines[q].find('goto')

		    	stmt = lines[q].strip()  # goto  __exit_loop_1; //ewrw
		    	stmt = stmt[:stmt.find(';')] # goto  __exit_loop_1         	
		    	destLabel = stmt[stmt.find('__exit_loop_'):]

		    	label = exitLabelDic[destLabel]
		    	pc_value = label[label.rfind('_')+1:] # 同一个__exit_loop可能对应了多个label (一个线程创建多次) 但其在线程的相对位置不变
		    	 
		    	if label != 'first': 
			    	lines[q] = ' ' *spaceNum + '__CPROVER_assume(__cs_pc_cs[' + thread_index + '] >= ' + str(int(pc_value)+1) + ');\n'
			    	lines[q] += ' '*spaceNum + '__cs_pc[' + thread_index + '] = ' + pc_value + ';\n'
			    	lines[q] += ' '*spaceNum + 'goto ' + next_label + ';\n'


		    q +=1	
		# 输出
		rows = ''      

		for line in lines:
		    rows += line + '\n'  
		# print(rows)

		self.output = rows

		

		