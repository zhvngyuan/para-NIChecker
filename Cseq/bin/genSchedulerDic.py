#coding=utf-8
"""
Changes:
    2024.09.24  Adjust the sturcture for reducing scheduling sequences
    2024.04.07  Add the function of generating the scheduling sequence configuration for the parallel execution

Author:
    zhang yuan

To do:
    Optimize the dictionary based on the interrupt mask list

"""
import math, sys, os
# from os import getrandom
import re
# from time import gmtime, strftime
import copy

sys.path.append(os.getcwd()[:os.getcwd().rfind('/')])

import random
import pickle
import nichecker
import core.module, core.parser
import core.utils
import pycparser.c_ast
import pycparserext.ext_c_generator
import pycparserext.ext_c_parser



class genSchedulerDic():
    # __threadName = ['main', 'main_task_0', 'svp_simple_001_001_isr_1_0', 'svp_simple_001_001_isr_2_0']

    def init(self):
        pass


    def generateSchedulerNameDic(self, outputfile, CONTEXTS, threadNameList):  # add by zy

        # print("\033[31mThis is generateSchedulerNameDic\033[0m")   
        self.schedulerNameDic = {}
        self.num = 0

        threadName = threadNameList[1:]
        # 计算线程名称列表的长度
        num_threads = len(threadName)
        schduler_num = (num_threads - 1) ** (CONTEXTS - 1)

        self.dfs('main_task_0', 0, CONTEXTS, threadName, [])
        # print(self.schedulerNameDic)
        # self.optimizeSchedulerNameDic(CONTEXTS)
        # print(self.schedulerNameDic)

        import json
        # 打开outputfile文件并准备写入
        fd = open(outputfile, 'w')
        # 将 schedulerNameDic 写入文件, 格式为 json
        json.dump(self.schedulerNameDic, fd)
        fd.close()


    def dfs(self, name, high, contexts, threadName, reslist):
        #
        # print(high, reslist, name)\
        # 复制列表 a = b[:]   a = b 不会复制列表，底层是一个列表
        localList = reslist[:]
        localList.append(name)

        if high == contexts - 1:
            self.schedulerNameDic[self.num] = localList
            self.num += 1
            return

        # self.schdulerName.append(name)

        for t in threadName:
            if t != name:
                # print(t)
                self.dfs(t, high + 1, contexts, threadName, localList)

    """
        优化schedulerNameDic字典, 根据不同的CONTEXTS值进行筛选
    """
    def optimizeSchedulerNameDic(self, CONTEXTS):

        optimizedDic = {}

        if CONTEXTS == 3:
            # 保留第一个和第三个元素相同的列表
            for key, value in self.schedulerNameDic.items():
                if len(value) >= 3 and value[0] == value[2]:
                    optimizedDic[len(optimizedDic)] = value
        elif CONTEXTS == 4:
            # 删除第一个和第三个元素相同的列表
            for key, value in self.schedulerNameDic.items():
                if len(value) < 3 or value[0] != value[2]:
                    optimizedDic[len(optimizedDic)] = value
        elif CONTEXTS == 5:
            # 删除第1和第3元素相同, 第1和第4元素相同, 第3和第5相同的列表
            for key, value in self.schedulerNameDic.items():
                # if  value[0] != value[2] and value[0] != value[3] and value[1] != value[3]:
                if  value[0] != value[2] and value[0] != value[3] and value[2] != value[4]:
                    optimizedDic[len(optimizedDic)] = value
        elif CONTEXTS > 5:
            # 删除第1和第3元素相同, 第1和第4元素相同, 第1和第5元素相同, 第2和第4元素相同,第4和第6相同的列表
            for key, value in self.schedulerNameDic.items():
                if  value[0] != value[2] and value[0] != value[3] and value[0] != value[4] and value[1] != value[3]  and value[3] != value[5]:
                    optimizedDic[len(optimizedDic)] = value

        self.schedulerNameDic = optimizedDic

    '''
        def generate_rules(contexts):
            rules = []
            for i in range(contexts - 2):  # i 从 0 到 contexts - 3
                for j in range(i + 2, contexts):  # j 从 i + 2 到 contexts - 1
                    rules.append((i, j))
            return rules

        # 示例：CONTEXTS = 7
        contexts = 7
        rules = generate_rules(contexts)
        print(rules)'
    '''
