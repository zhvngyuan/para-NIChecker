#coding=utf-8
"""
Changes:
    2025.03.17  生成scheduling sequence 和tile selection组合的配置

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

import core.module, core.parser
import core.utils
import pycparserext.ext_c_parser


class genSchedulerDic():
    '''
        First partitioning phase: generate scheduling sequences
    '''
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


class partitionFuncConfig():
    '''
        Second partitioning phase: generate tile selections
    '''
    def __init__(self, data, windowWidth, pickWindow, instanceslimit,
                    consecutive=True, memoryguard=True, double=False, skiplist={}):
        '''
            data: threads specs
            windowWidth: length of windows
            pickWindow: number of windows
            instanceslimit: the number of instances
            consecutive: whether the windows are consecutive
            memoryguard: automatic prevent memory consumption when the number is huge
            double: choose double windows
        '''
        self.data = data
        self.generatedData = {}   # This object is for json file
        self.windowWidth = windowWidth
        self.realWindowWidth = windowWidth
        self.pickWindow = pickWindow
        self.limit = instanceslimit
        self.consecutive = consecutive
        self.memoryguard = memoryguard
        self.double = double    # shift windows
        if self.double:
            self.windowWidth = int(self.windowWidth/2)
        self.skiplist = skiplist



    def generatingConfig(self, outputfile, softLimit=0, hardLimit=0,
            verbose=False, randomness=True, start=0):
        ''' Automatic generating configuration file for generating instances
        '''
        print("This is generatingConfig")
        # read context switch lines
        lines = self.data.splitlines()
        # print lines

        # self.data is the information of the last context switch of each thread
        self.data = {}
        for l in lines:
            print(l)
            if 'context-switch' not in l:
                d = l.split(':')
                # print('utils.func_generatingConfig:',d)
                
                self.data[d[0].strip()] = int(d[1].strip())
        # print self.data

        # For each thread create a list of partitioning point
        # For example:
        #   main: 0, 3, 5
        #   t1: 0, 5, 10, ..
        threadsPartitioningPoints = {}
        for thread in self.data:
            max_contextswitch = self.data[thread]
            threadsPartitioningPoints[thread] = []
            if thread not in self.skiplist and self.windowWidth < max_contextswitch - 2 and self.realWindowWidth*self.pickWindow < max_contextswitch:
                i = 1
                while i < max_contextswitch:
                    lrange = i
                    rrange = i + self.windowWidth - 1
                    if rrange > max_contextswitch:
                        rrange = max_contextswitch
                    threadsPartitioningPoints[thread].append((lrange, rrange))
                    i = rrange + 1
            else:  # No need to divide window if this window is nearly the size of thread
                l = []
                l.append((1, max_contextswitch))
                threadsPartitioningPoints[thread].append(tuple(l))
        # print threadsPartitioningPoints

        # for each thread, list every possible choice of windows
        threadNames = []   # name of each thread
        threadInstances = []   # list of threads
        # print("utils.generatingConfig: threadsPartitioningPoints")
        # print(threadsPartitioningPoints)

        for thread in threadsPartitioningPoints:
            threadNames.append(thread)
            if self.pickWindow >= len(threadsPartitioningPoints[thread]):
                threadsPartitioningPoints[thread] = []    # pick whole thread when #windows > #points
                l = []
                l.append((1, self.data[thread]))
                threadsPartitioningPoints[thread].append(tuple(l))
                threadInstances.append(threadsPartitioningPoints[thread])
            else:
                if self.double:
                    # Generate random combinations
                    if randomness:
                        threadInstances.append([t for t in generateCombinationDoubleWindowsRandomize(threadsPartitioningPoints[thread], self.pickWindow, softLimit, consecutive=self.consecutive)])
                    else:
                        threadInstances.append([t for t in generateCombinationDoubleWindows(threadsPartitioningPoints[thread], self.pickWindow, softLimit, consecutive=self.consecutive)])

                else:
                    totalCombinations = binomial_coefficients(len(threadsPartitioningPoints[thread]), self.pickWindow, self.consecutive)
                    if totalCombinations > 10000000 and self.memoryguard:
                        print "WARNING: The number of combinations for %s is gigantic (%s), limiting to 1000000" % (thread, totalCombinations)
                        # Put a softlimit here to prevent memory exploding
                        threadInstances.append([t for t in generateCombinations(threadsPartitioningPoints[thread], self.pickWindow, totalCombinations, consecutive=self.consecutive, limit=1000000, randomness=randomness)])
                    else:
                        # threadInstances.append([t for t in itertools.combinations(threadsPartitioningPoints[thread], self.pickWindow)])
                        threadInstances.append([t for t in generateCombinations(threadsPartitioningPoints[thread], self.pickWindow, totalCombinations, consecutive=self.consecutive)])
        # print threadInstances, "111"

        # Generate Cartesian product of all thread instances
        # Now improving with iteration of one by one
        totalPossibleInstances, stringTotal = calculateProduct(threadInstances)
        print "Total possible instances is", totalPossibleInstances, ":", stringTotal

        # There is a hard limit
        if hardLimit != 0 and totalPossibleInstances > hardLimit:
            return False

        hasSoftlimit = False
        softlimitedInstances = totalPossibleInstances
        # There is a soft limit
        if softLimit != 0:
            if totalPossibleInstances > softLimit:
                hasSoftlimit = True
                softlimitedInstances = softLimit

        sys.stdout.flush()

        chosenInstances = softlimitedInstances
        if self.limit != 0:
            chosenInstances = self.limit

        partial = False   # Determine if instance generating is random or not
        sampleList = {}
        if softlimitedInstances > chosenInstances:
            partial = True
            if randomness:
                sampleList = random.sample(xrange(softlimitedInstances), chosenInstances)
                sampleList = list2dict(sampleList)
            else:
                sampleList = list2dict([i for i in range(start, min(start + chosenInstances, softlimitedInstances))])
        else:
            chosenInstances = softlimitedInstances

        index = 0
        numInstance = 0
        for item in itertools.product(*threadInstances):
            if not partial:     # Generating all possible instances
                key = 's%s' % index
                self.generatedData[key] = {}   # Each sample
                for i in range(0, len(item)):
                    self.generatedData[key][threadNames[i]] = item[i]
                numInstance += 1
            else:
                if index in sampleList:
                    key = 's%s' % index
                    self.generatedData[key] = {}   # Each sample
                    for i in range(0, len(item)):
                        self.generatedData[key][threadNames[i]] = item[i]
                    numInstance += 1
            if numInstance >= chosenInstances:
                break
            index += 1

        if verbose:
            if partial:
                if hasSoftlimit:
                    print chosenInstances, ' instances (random from first %s of %s)' % (softlimitedInstances, totalPossibleInstances)
                else:
                    print chosenInstances, ' instances (random from %s=%s)' % (stringTotal, totalPossibleInstances)
            else:
                print chosenInstances, 'instances'

        fd = open(outputfile, 'w')
        json.dump(self.generatedData, fd)
        fd.close()
        return chosenInstances, True



class configGenerator:
    '''
        Combination: one scheduling sequence to one tile selection  
    '''
    def __init__(self):
        pass