# coding=utf-8
""" CSeq Program Analysis Framework
    function unwind  module
	
Author:
    ql

Changes:
    void isr_1() { body }  ==>
    void isr_1() {
        int funcunwind_t = 0; while(funcunwind_t < N){ funcunwind_t++; body }
    }

To do:
  

"""

import os, sys, getopt, time, pickle
import pycparserext.ext_c_parser, pycparser.c_ast, pycparserext.ext_c_generator
import core.module, core.parser, core.utils


class funcunwind(core.module.Translator):

    def init(self):
        pass

    def loadfromstring(self, string, env):
        self.funcExeNum = 1
        try:
            self.funcExeNum = int(env.funcExeNum)
        except (ValueError, TypeError):
            print('para funcExeNum is not a int')

        super(funcunwind, self).loadfromstring(string, env)

    def visit_FuncDef(self, n):
        if self.funcExeNum != 1 and (n.decl.name.find('isr') != -1 or n.decl.name.find('ISR') != -1):

            decl = self.visit(n.decl)
            body = ''
            tmp = ''
            if n.body.block_items:
                for stmt in n.body.block_items:
                    if ((type(stmt) == pycparser.c_ast.Label and self.visit(stmt).startswith('__exit_' + n.decl.name)) or
                            (type(stmt) == pycparser.c_ast.FuncCall and type(stmt.name) == pycparser.c_ast.ID and stmt.name.name == 'pthread_exit')):
                        tmp += ''.join(self._generate_stmt(stmt))
                    else:
                        body += ''.join(self._generate_stmt(stmt))

            s = '%s {int funcunwind_t = 0; while(funcunwind_t < %s){ funcunwind_t++; %s } %s }' %(decl, self.funcExeNum, body, tmp)
            return s
        else:
            return super(funcunwind, self).visit_FuncDef(n)

