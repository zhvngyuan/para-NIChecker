""" CSeq C Sequentialization Framework
	mapper module

	maps from variables in the input program to propositional variables in the propositional formula (based on our forked version of CBMC)

	written by Omar Inverso.
"""
VERSION = 'mapper-2018.05.24'
#VERSION = 'mapper-2018.04.21'
#VERSION = 'feeder-2015.07.16'     # CSeq 1.0 Release - ASE2015
"""

Prerequisites:
	Input parsable by the backend.

Note: when the map lookup is insuccessfully there may be three cases:
	1. you are not using the modified CBMC version that generates an extended map at the end of the DIMACS fie
	2. the input program is very simple and thus trivially verifies safe, so the DIMACS is not generated
	3. the variable or function name is wrong.

TODO:
	- add explicit timeout parameter (now hardcoded) for generating the propositional formula
	- when the backend is not available, there should be an exception.

Changelog:
	2018.04.21  forked from latest stable feeder module
"""

import os, sys, getopt, time, signal, subprocess, shlex
import math
from threading import Timer
import pycparser.c_parser, pycparser.c_ast, pycparser.c_generator
import core.module, core.parser, core.utils
from core.module import ModuleError

'''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''

				  Options and Parameters below.

'''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''''
backendFilename = {}
backendFilename['cbmc'] = './cbmc2'

cmdLineOptions = {}
cmdLineOptions['cbmc'] = ' ';


class mapper_parallel(core.module.BasicModule):
	def init(self):
		self.inputparam('backend', 'backend', 'b', default='cbmc', optional=False)
		self.inputparam('contexts', 'execution contexts', 'r', None, False)
		self.inputparam('unwind', 'loop unwind bound', 'u', '1', False)
		##### #### ##### self.addInputParam('assume', 'analyse under assumptions', 'a', default='',optional=True)
		#self.addInputParam('time', 'analysis time limit (in seconds)', 't', '3600000', False)
		#self.addInputParam('savemap', 'save map ', '', default=False, optional=True)
		self.inputparam('cores', 'number of cores (power of two) for parallel analysis (0 = auto)', 'c', '1', False)
		self.inputparam('physical-cores', 'number of physical cores to use for parallel analysis (default = same as --cores)', 'p', default=0, optional=True)
		self.inputparam('no-simplify', 'disable propositional simplification in the backend', '', default=False, optional=True)
		self.inputparam('reuse-dimacs', 'assume DIMACS formula for symbols lookup already exists', '', default=False, optional=True)
		self.outputparam('extrargs')


	def loadfromstring(self, string, env):
		extrargs = []
		contexts = 0
		cmdline = ''

		contexts = int(self.getinputparam('contexts'))
		unwind =  int(self.getinputparam('unwind'))
		backend = self.getinputparam('backend')
		cores = int(self.getinputparam('cores'))  #TODO: check cores is power of two
		log = int(math.log(float(cores),2.0))

		backend = 'cbmc'
		if backend != 'cbmc': self.error("backend (%s) not supported" % backend)

		self.nodimacs = False # always generate the DIMACS file by default

		if self.getinputparam('reuse-dimacs') is not None:
			self.nodimacs = True

		seqfile = core.utils.rreplace(env.inputfile, '/', '/_cs_', 1) if '/' in env.inputfile else '_cs_' + env.inputfile
		core.utils.saveFile(seqfile, string)
		# logs/
		outfile = '%s.u%sc%s.dimacs' %(seqfile,unwind,contexts)

		if self.nodimacs == False:
			cmdline = backendFilename[backend] + " " + seqfile + " --dimacs --outfile " + outfile   #cmdline = backendFilename[backend] + " " + seqfile + " --dimacs | grep \"c \""    #--outfile " + seqfile+".dimacs"
			command = core.utils.Command(cmdline)
			out,err,code, _ = command.run(timeout=int(36000))   # store stdout, stderr, process' return value
		else:
			self.warn('reusing DIMACS file (%s) saved previously' % outfile)


		out = core.utils.printFile(outfile)


		if out is None:
 			self.error('unable to open DIMACS file (%s)' % outfile)


		''' Scan the (comments in the) DIMACS encoding to
		    extract the identifiers of the propositional variables for the
		    given local variable of the given function.
		'''
		####function = 'main'
		####variable = '__cs_out_0_1'
		####key = 'c %s::1::%s!0@1#1 ' %(function,variable)
		lines = out.splitlines()

		'''
		key = 'c main::1::__cs_out_0_1!0@1#1 '
		firstvar = lastvar = 0
		lines = out.splitlines()

		if len(lines) == 1:
 			self.error('no map generated due to program trivially verified safe')

		for line in lines:
			if line.startswith(key):
				line = line[len(key):]
				firstvar = int(line[:line.find(' ')])   # least significant digit
				lastvar = int(line[line.rfind(' '):])   # most significant digit

		if firstvar == 0:
			#self.warn('unable to find map entry for the given variable')
 			self.error('unable to find map entry for the given variable')

 		#print "[[[%s..%s]]]" %(firstvar, lastvar)
 		#print "CONTEXTS: %s" % contexts
		#print "boh: %s" %(sizeofoneelement)

 		#
 		sizeofoneelement = (lastvar-firstvar+1)/(contexts+1)

		'''
		get_bin = lambda x, n: format(x, 'b').zfill(n)

		varset = []
		'''
		print ("CORES %s" % cores)
		#if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_out_0_1!0@1#1 ',lines))
		size = self.findpropositionalvarsize('c main::1::prova!0@1#1 ',lines)
		threadcount = size/contexts
		tidmux1 = self.findpropositionalvar('c main::1::prova!0@1#1 ',lines,threadcount)

		

		exit(1)
		'''    													
		tid_bitwidth = self.findpropositionalvarsize('c main::1::__cs_tid!0@1#1 ',lines)/contexts
		cs_bitwidth = self.findpropositionalvarsize('c main::1::__cs_cs!0@1#1 ',lines)/contexts
		
		# split on least significant digits of the symbolic variables that represent the context-switch points
		if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,1*tid_bitwidth))
		if cores >= 4: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,2*tid_bitwidth))
		if cores >= 8: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,3*tid_bitwidth))
		if cores >= 16: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,4*tid_bitwidth))
		if cores >= 32: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,5*tid_bitwidth))
		if cores >= 64: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,6*tid_bitwidth))
		if cores >= 128: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,7*tid_bitwidth))
		if cores >= 256: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,8*tid_bitwidth))
		if cores >= 512: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,9*tid_bitwidth))
		if cores >= 1024: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,10*tid_bitwidth))
		
		'''
		if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,1*cs_bitwidth))
		if cores >= 4: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,2*cs_bitwidth))
		if cores >= 8: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,3*cs_bitwidth))
		if cores >= 16: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,4*cs_bitwidth))
		'''

		'''
		if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,1*tid_bitwidth))
		if cores >= 4: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,1*cs_bitwidth))
		if cores >= 8: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,2*tid_bitwidth))
		if cores >= 16: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,2*cs_bitwidth))
		'''

		'''
		if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,1*cs_bitwidth))
		if cores >= 4: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,1*tid_bitwidth))
		if cores >= 8: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,2*cs_bitwidth))
		if cores >= 16: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,2*tid_bitwidth))
		'''

		'''
		if cores >= 2: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,1*tid_bitwidth))
		if cores >= 4: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,2*cs_bitwidth))
		if cores >= 8: varset.append(self.findpropositionalvar('c main::1::__cs_cs!0@1#1 ',lines,1*cs_bitwidth))
		if cores >= 16: varset.append(self.findpropositionalvar('c main::1::__cs_tid!0@1#1 ',lines,2*tid_bitwidth))
		'''

		if cores > 1:
			#for k in range(0,cores): 
				#extrarg = " --assume %s=%s" %(firstvar+sizeofoneelement, get_bin(k,log))
				#extrargs.append(extrarg)	
				###print "+ + + + + extra arg: %s" % extrarg
			for k in range(0,cores): 
				extrarg = " --assume "

				boh = '%s' % get_bin(k,log)

				i=0
				for v in varset:					
					extrarg += "%s=%s%s" %(v, 0 if boh[i]=='0' else 1, ',' if i<len(varset)-1 else '')
					i+=1

				extrargs.append(extrarg)	
				#print " + + + + + + %s" % extrargs

		#if 'warning' in err: self.warn('warnings on stderr from the backend')

		# to parallel feeder
		####core.utils.saveFile(seqfile+".map", out)
		self.setoutputparam('extrargs', extrargs)

		self.output = string


	# find the propositional variable that encodes
	# the least significant digit of the program variable
	# associated with the given key.
	def findpropositionalvar(self,key,lines,offset=0):
		''' Scan the (comments in the) DIMACS encoding to
		    extract the identifiers of the propositional variables for the
		    given local variable of the given function.
		'''
		###key = 'c main::1::__cs_out_0_1!0@1#1 '
		firstvar = lastvar = 0

		if len(lines) == 1:
 			self.warn('no map generated due to program trivially verified safe')

		for line in lines:
			#print line
			if line.startswith(key):
				line = line[len(key):]
				firstvar = int(line[:line.find(' ')])   # least significant digit
				lastvar = int(line[line.rfind(' '):])   # most significant digit

		#print("firstvar = %s    lastvar=%s   offset = %s" %(firstvar,lastvar,offset))

		if int(firstvar) + int(offset) <= int(lastvar):
			return int(firstvar) + int(offset)
		else:
			return None

	# todo: error check, e.g. when    var = 401 402 F F F F this fails
	def findpropositionalvarsize(self,key,lines):
		''' Scan the (comments in the) DIMACS encoding to
		    extract the identifiers of the propositional variables for the
		    given local variable of the given function.
		'''
		###key = 'c main::1::__cs_out_0_1!0@1#1 '
		firstvar = lastvar = 0

		if len(lines) == 1:
 			self.warn('no map generated due to program trivially verified safe')

		for line in lines:
			if line.startswith(key):
				line = line[len(key):]
				firstvar = int(line[:line.find(' ')])   # least significant digit
				lastvar = int(line[line.rfind(' '):])   # most significant digit

		return int(lastvar)-int(firstvar)+1
