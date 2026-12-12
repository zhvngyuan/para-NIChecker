#!/usr/bin/env python2
#coding=utf-8
import collections
import getopt
import subprocess
import sys, os
import pickle
import time
import dataType
import shutil
# Modules import
from Cseq.bin import translator_handler, backend_handler, log_handler
import sys
from contextlib import contextmanager

"""
Change log: 
            2025-03-03 增加function partitioning configuration 的优化 --para_NIChecker
            2024-10-07 整合verismart中环境变量和函数到nichecker.py中
            2024-09-26 优化命令行参数设置
"""
VERSION = "NIChecker-2.0-2024.09.26"

def usage(cmd, errormsg='', showHelp=True):
    if showHelp:
        print ("")
        print (" NIChecker | Nested Interrupts Checker")
        print ("")
        print (" Usage:")
        print ("     %s [options] FILE (.c)" % cmd)
        print ("")
        print (" general options:")
        print ("     -h, --help                           display this message")
        print ("     -v, --version                        show version number")
        print ("")
        print (" bounded program options:")
        print ("     -u<X>,--unwind<X>                    unwind all loops (default: 1)")
        print ("     -r<X>,--rounds<X>                     number of round-robin schedules (default: 1)")
        print (" parallel verification options:")
        print ("     --subScheduler                       select sub-scheduler for parallel mode")
        print ("     --cseqparallel                       Cseq parallel version (PPoPP2020Inverso)")
        print ("     --contexts<X>                        contexts for shceduling ISRs (default: 1)")
        print ("     --cores<X>                           number of processors for parallel mode (default: 4)")
        print ("     --tileFilter                         enable tile selection filter for function partitioning (default: off)")
        print ("     --tileFilterMode=<afs|bfs>           tile filter strategy when --tileFilter is on (default: afs)")
        print (" verification options:")
        print ("     --SVP                                verify atomicity violation property(Need paratermeters: type global_v, pattern; mode.txt)")
        print ("   -S,--analysis-mode=<X>                mode {normal, swarm} default: swarm")
        print ("    --funcPartition                      partition functions (parallization in verismart style)")
        print ("")

    if errormsg:
        print(errormsg + '\n')
    sys.exit(1)

class Tee:
    # 将输出复制一份到文件的同时也输出到终端
    def __init__(self, *files):
        self.files = files

    def write(self, obj):
        for f in self.files:
            f.write(obj)

    def flush(self):
        for f in self.files:
            f.flush()

# 保存终端输出的文件到指定路径 eg. ~/file/output.log
@contextmanager
def redirect_stdout_to_file(file_path):
    original_stdout = sys.stdout
    with open(file_path, 'w') as f:
        sys.stdout = Tee(original_stdout, f)
        try:
            yield
        finally:
            sys.stdout = original_stdout


def calTime(output, env):
    lines = output.split('\n')
    tmp = lines[-4].strip()
    t1 = float(tmp[tmp.rfind(' ')+1:])
    env['cbmcTimeSum'] += t1
    tmp2 = lines[-3].strip()
    tmp2 = tmp2[tmp2.find(',')+1:]
    tmp2 = tmp2[tmp2.find(',')+1:]
    t2 = float(tmp2[7:tmp2.find(' s,')])
    env['modulesTimeSum'] += t2

    # print(len(lines), lines[-3], lines[-4])
    # q = 0
    # while q < len(lines):
    #     if lines[q].strip().startswith('feeder'):


def reset_memory_peaks(env):
    env['peak-gen-kb'] = 0
    env['peak-verify-kb'] = 0


def print_memory_summary(env):
    peak_gen_kb = env.get('peak-gen-kb', 0)
    peak_verify_kb = env.get('peak-verify-kb', 0)
    try:
        peak_gen_kb = int(peak_gen_kb)
    except (TypeError, ValueError):
        peak_gen_kb = 0
    try:
        peak_verify_kb = int(peak_verify_kb)
    except (TypeError, ValueError):
        peak_verify_kb = 0
    if peak_gen_kb < 0:
        peak_gen_kb = 0
    if peak_verify_kb < 0:
        peak_verify_kb = 0
    peak_overall_kb = max(peak_gen_kb, peak_verify_kb)
    print("[mem][summary] gen=%.2fMB verify=%.2fMB overall=%.2fMB" % (
        peak_gen_kb / 1024.0, peak_verify_kb / 1024.0, peak_overall_kb / 1024.0))
    sys.stdout.flush()


def searchFunc(inputfile):
    # 输入源程序路径 支持中断和多线程程序  返回其中的线程函数 列表
    funcInfo = collections.OrderedDict()

    source = open(inputfile, "r")
    lines = (source.read()).split('\n')

    q = 0
    while q < len(lines):
        if lines[q].strip().startswith('//'):
            q += 1
            continue
        if lines[q].strip().startswith('/*'):
            while lines[q].strip().endswith('*/') == False:
                q += 1
            q += 1
            continue
        if lines[q].find('//') != -1 and lines[q].find("priority") == -1:
            # 去掉该行后面的注释 因为可能导致函数搜索错误
            lines[q] = lines[q][:lines[q].find('//')]
            pass

        if ((lines[q].find('interrupt') != -1 or lines[q].find('ISR') != -1 or lines[q].find('isr') != -1) and
                (lines[q].find(';') == -1 and lines[q].find('*') == -1 and lines[q].find('void') != -1)):
            # print(lines[q])
            # void interrupt_low_0()  定义时 不能是被调用时 不能是在多线程里名字含有

            name = lines[q][lines[q].find('d') + 2:lines[q].find('(')]
            funcInfo[name] = dataType.isrInfo("random")
            if lines[q-1].find("priority") != -1:
                index = lines[q-1].rfind(" ")+1
                funcInfo[name].prio = int(lines[q-1][index:].strip())
            # print(funcInfo[name].prio)

            # isMt = False
        q += 1

    return funcInfo

def searchAndConvert(inputfile, env):
    # 输入源程序路径 支持中断和多线程程序 搜索中断函数名 再 将其转化为多线程程序
    #   对中断程序先 返回其中的中断及优先级 再转为多线程
    #   对多线程程序 不进行转化
    isMt = True
    funcInfo = collections.OrderedDict()
    source = open(inputfile, "r")
    lines = (source.read()).split('\n')

    # 修改中断函数和main函数 定义的形式 并计算while(1)里语句数
    statementsInWhile = 0
    q = 0
    while q < len(lines):
        if lines[q].strip().startswith('//'):
            q += 1
            continue
        if lines[q].strip().startswith('/*'):
            while lines[q].strip().endswith('*/') == False:
                q += 1
            q += 1
            continue

        if lines[q].strip().find('//') != -1 and lines[q].find("priority") == -1:
            # 去掉该行后面的注释 因为可能导致函数搜索错误
            lines[q] = lines[q][:lines[q].find('//')]

        if ((lines[q].find('interrupt') != -1 or lines[q].find('ISR') != -1 or lines[q].find('isr') != -1) and
                lines[q].find(';') == -1 and lines[q].find('*') == -1 and lines[q].find('void') != -1):
            # void interrupt_low_0()   void interrupt_low_0(void)  定义时 不能是被调用时

            isMt = False
            name = lines[q][lines[q].find('d') + 2:lines[q].find('(')]
            if lines[q-1].find("priority") != -1:
                funcInfo[name] = dataType.isrInfo("random")
                index = lines[q - 1].strip().rfind(" ") + 1
                funcInfo[name].prio = int(lines[q - 1][index:].strip())

                lines[q] = lines[q].replace('void ', 'void *')
                if lines[q].count('void') == 2:
                    lines[q] = lines[q].replace('(void', '(void *arg')
                elif lines[q].count('void') == 1:
                    lines[q] = lines[q].replace('(', '(void *arg')

        if lines[q].find('main(') != -1:
            # int main(void)  int main()    void main(void)   void main()

            left = lines[q].find('(')
            leftString = lines[q][:left]
            lines[q] = lines[q].replace(leftString, 'void *main_task')
            if lines[q].count('void') == 2:
                lines[q] = lines[q].replace(')', ' *arg)')
            elif lines[q].count('void') == 1:
                lines[q] = lines[q].replace(')', 'void *arg)')

        if lines[q].find('while(1)') != -1 or lines[q].find('while (1)') != -1:  # 计算while(1)里语句数 默认一行只能有一个 {或 }
            symbol = []
            symbol.append('{')
            while len(symbol) != 0:
                q += 1
                if lines[q].find('{') != -1:
                    symbol.append('{')
                if lines[q].find('}') != -1:
                    symbol.pop()
                # 此while(1) 内语句数计算不准确，需要考虑函数调用的情况 或者内联后计算
                statementsInWhile += lines[q].count(';')
                # print(statementsInWhile)
        q += 1

    env['isMt'] = isMt
    if isMt:
        return funcInfo

    # 对中断程序 加main函数
    threadNum = collections.OrderedDict()
    unwind = env['unwind']
    rounds = env['rounds']
    contexts = env['contexts'] # add by zy
    for func_name in funcInfo:
        kind = funcInfo[func_name].kind
        if kind == 'random':
            threadNum[func_name] = 1  # rounds
        if kind == 'timer':
            threadNum[func_name] = unwind * statementsInWhile / funcInfo[func_name].t
        if kind == 'event':
            threadNum[func_name] = unwind

    if env['debug']:
        print('func_searchAndConvert 中断函数需要创建的线程数：')
        print(threadNum)

    lines.append('int main(){')
    lines.append('  pthread_t t0')
    k = len(lines)

    i = 1
    for func_name in threadNum:
        for j in range(threadNum[func_name]):
            lines[k - 1] += ', t'
            lines[k - 1] += str(i)
            i += 1
    lines[k - 1] += ';'

    lines.append('  pthread_create(&t0, 0, main_task, 0);')
    i = 1
    for func_name in threadNum:
        for j in range(threadNum[func_name]):
            lines.append("  ")
            lines[k + 1] += 'pthread_create(&t'
            lines[k + 1] += str(i) + ', 0, '
            lines[k + 1] += func_name
            lines[k + 1] += ', 0);'
            k += 1
            i += 1
    lines.append('}')

    # 输出
    rows = ''
    # 加头文件
    # rows += '#include <pthread.h>' + '\n'
    # rows += '#include <assert.h>' + '\n'
    rows += 'typedef int pthread_t;' + '\n'

    for line in lines:
        rows += line + '\n'

    mt_file = build_seqFile_name(inputfile, True)
    file = open(mt_file, 'w')
    file.write(rows)
    file.close()
    env['mtFile'] = mt_file
    # print("generator multithread file in " + mt_file)
    # print(rows)

    return funcInfo

def build_seqFile_name(name, conv=False):
    list = name.split('/')
    if conv == False:
        list[-1] = "_cs_" + list[-1]
    else:
        list[-1] = "_mt_" + list[-1]
    i = 1
    file_name = list[0]
    while i < len(list):
        file_name = file_name + "/" + list[i]
        i = i + 1
    return file_name

def checkCommandLine(cmd, env):
    if env['sv-comp'] and not env['singlefile']:
        usage(cmd, "error: only allow single file for sv-comp input .i file", showHelp=False)
        sys.exit(2)

    if env['soft-unwind-max'] != 0 and not env['softunwindbound']:
        usage(cmd, "error: --for-max-unwind requires setting option --softunwindbound", showHelp=False)
        sys.exit(2)

    if (env['automatic'] and env['picked-window'] <= 0):
        usage(cmd, "error: please provide parameters for automatic generating test cases (SWARM)", showHelp=False)
        sys.exit(2)

def analysisSwarm(env, preprocessedoutfile, logger, realstarttime):
    # Generate .json file
    data = {
        'window-length': env['window-length'],
        'picked-window': env['picked-window'],
        'instances-limit': env['instances-limit'],
        'scatter': env['scatter'],
        'shifted-window': env['shifted-window'],
        'skip-thread': env['skip-thread'],
        'soft-limit': env['soft-limit'],
        'hard-limit': env['hard-limit'],
        'no-random': env['no-random'],
        'start-sample': env['start-sample']
    }
    # print("\033[1mGenerate Json\033[0m")
    import json
    with open('swarmEnv.json', 'w') as f:
        json.dump(data, f)


    if env['sequential-analysis']:    # Sequential analysis mode
        logger.record("Sequential analysis\n")
        seqoutfilelist, result = translator_handler.callTranslatorSwarmSA(env, preprocessedoutfile, logger)
        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
        if env['seq-only']:
            sys.exit(0)
        # Debug, override initial time out
        env['timeout'] = max(env['timelimit'], env['initial-timeout'])
        backend_handler.callBackendSwarmSA(env, seqoutfilelist, realstarttime, logger)
        if not env['keep-files']:
            for f in seqoutfilelist:
                try:
                    os.remove(f)
                except os.error:
                    pass
        logger.writelog()
        logger.savereport()
        sys.exit(0)  # Successfully return
    else:
        """
            METHOD 2: sequentialization + swarm technique
        """
        ''' 3. Call TRANSLATOR and save the files as '_cs_......'
        '''
        seqoutfilelist, result = translator_handler.callTranslatorSwarm(env, preprocessedoutfile, logger)
        #print("verismart.analysisSwarm: seqfileList")
        #print(seqoutfilelist)
        #print('')

        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)

        if env['seq-only']:
            sys.exit(0)

        ''' 4. Call BACKEND on _cs_....... files
        '''
        backend_handler.callBackendSwarm(env, seqoutfilelist, realstarttime, logger)

        if env['archive']:
            dirname, filename = os.path.split(os.path.abspath(preprocessedoutfile))
            swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            shutil.make_archive(swarmdirname, 'tar', swarmdirname)
            shutil.rmtree(swarmdirname, True)

        logger.writelog()
        logger.savereport()
        sys.exit(0)  # Successfully return

# 生成用于并行的顺序程序并验证
def analysisSwarmSubFunc(env, preprocessedoutfile, logger, realstarttime):
    # Generate .json file
    data = {
        'window-length': env['window-length'],
        'picked-window': env['picked-window'],
        'instances-limit': env['instances-limit'],
        'scatter': env['scatter'],
        'shifted-window': env['shifted-window'],
        'skip-thread': env['skip-thread'],
        'soft-limit': env['soft-limit'],
        'hard-limit': env['hard-limit'],
        'no-random': env['no-random'],
        'start-sample': env['start-sample']
    }
    import json
    with open('swarmEnv.json', 'w') as f:
        json.dump(data, f)

    if env['sequential-analysis']:    # Sequential analysis mode
        logger.record("Sequential analysis\n")
        seqoutfilelist, result = translator_handler.callTranslatorSwarmSubFunc(env, preprocessedoutfile, logger)
        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
        if env['seq-only']:
            sys.exit(0)
        # Debug, override initial time out
        env['timeout'] = max(env['timelimit'], env['initial-timeout'])
        backend_handler.callBackendSwarmSA(env, seqoutfilelist, realstarttime, logger)
        if not env['keep-files']:
            for f in seqoutfilelist:
                try:
                    os.remove(f)
                except os.error:
                    pass
        logger.writelog()
        logger.savereport()
        # sys.exit(0)  # Successfully return # 注释掉，因为要检测mode.txt中多个变量个模式
    else:
        """
            METHOD 2: sequentialization + swarm technique
        """
        ''' 3. Call TRANSLATOR and save the files as '_cs_......'
        '''

        seqoutfilelist, result = translator_handler.callTranslatorSwarmSubFunc(env, preprocessedoutfile, logger)
        # print("verismart.analysisSwarmSub: Non sequential-analysis")

        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
        try:
            renameFile(env, preprocessedoutfile)
        except Exception as e:
            print("An error occurred:%s" % e)

        ''' 4. Call BACKEND on _cs_....... files
        '''
        backend_handler.callBackendSwarm(env, seqoutfilelist, realstarttime, logger)



        if env['archive']:
            dirname, filename = os.path.split(os.path.abspath(preprocessedoutfile))
            import json
            with open('data.json', 'r') as json_file:
                data = json.load(json_file)
            var = data.get('var', '')  # 获取键 'var' 的值，如果不存在则默认是空字符串
            mode = data.get('mode', '')  # 获取键 'mode' 的值，如果不存在则默认是空字符串
            # 原目录名
            old_dirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            # 新目录名
            # swarmdirname = dirname + '/' + filename[:-2] + '.%s.swarm%s/' % (var, env['suffix'])
            swarmdirname = dirname + '/' + filename[:-2] + '.%s_%s.swarm%s/' % (var, mode, env['suffix'])
            
            # 修改目录名
            if os.path.exists(old_dirname):  # 确保原目录存在
                os.rename(old_dirname, swarmdirname)
            # swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            shutil.make_archive(swarmdirname, 'tar', swarmdirname)
            shutil.rmtree(swarmdirname, True)

        logger.writelog()
        logger.savereport()
        # sys.exit(0)  # Successfully return # 注释掉，因为要检测mode.txt中多个变量个模式，否则只检测第一个
# --seq-only
def analysisSwarmSubFuncSeqOnly(env, preprocessedoutfile, logger, realstarttime):
    # Generate .json file
    data = {
        'window-length': env['window-length'],
        'picked-window': env['picked-window'],
        'instances-limit': env['instances-limit'],
        'scatter': env['scatter'],
        'shifted-window': env['shifted-window'],
        'skip-thread': env['skip-thread'],
        'soft-limit': env['soft-limit'],
        'hard-limit': env['hard-limit'],
        'no-random': env['no-random'],
        'start-sample': env['start-sample']
    }
    import json
    with open('swarmEnv.json', 'w') as f:
        json.dump(data, f)

    if env['sequential-analysis']:    # Sequential analysis mode
        logger.record("Sequential analysis\n")
        seqoutfilelist, result = translator_handler.callTranslatorSwarmSubFunc(env, preprocessedoutfile, logger)
        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
        if env['seq-only']:
            sys.exit(0)
        # Debug, override initial time out
        env['timeout'] = max(env['timelimit'], env['initial-timeout'])
        backend_handler.callBackendSwarmSA(env, seqoutfilelist, realstarttime, logger)
        if not env['keep-files']:
            for f in seqoutfilelist:
                try:
                    os.remove(f)
                except os.error:
                    pass
        logger.writelog()
        logger.savereport()
        # sys.exit(0)  # Successfully return # 注释掉，因为要检测mode.txt中多个变量多个模式
    else:
        """
            METHOD 2: sequentialization + swarm technique
        """
        ''' 3. Call TRANSLATOR and save the files as '_cs_......'
        '''

        seqoutfilelist, result = translator_handler.callTranslatorSwarmSubFunc(env, preprocessedoutfile, logger)
        # print("verismart.analysisSwarmSub: Non sequential-analysis")

        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
         
        try:
            renameFile(env, preprocessedoutfile)
        except Exception as e:
            print("An error occurred:%s" % e)


        if env['archive']:
            dirname, filename = os.path.split(os.path.abspath(preprocessedoutfile))
            import json
            with open('data.json', 'r') as json_file:
                data = json.load(json_file)
            var = data.get('var', '')  # 获取键 'var' 的值，如果不存在则默认是空字符串
            mode = data.get('mode', '')  # 获取键 'mode' 的值，如果不存在则默认是空字符串
            # 原目录名
            old_dirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            # 新目录名
            # swarmdirname = dirname + '/' + filename[:-2] + '.%s.swarm%s/' % (var, env['suffix'])
            swarmdirname = dirname + '/' + filename[:-2] + '.%s_%s.swarm%s/' % (var, mode, env['suffix'])
            # 修改目录名
            if os.path.exists(old_dirname):  # 确保原目录存在
                os.rename(old_dirname, swarmdirname)
            # swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            shutil.make_archive(swarmdirname, 'tar', swarmdirname)
            shutil.rmtree(swarmdirname, True)

''' 读取当前检测的变量和模式，用于重命名配置文件，以防检测多个原子违反时配置文件被覆盖'''
def renameFile(env, preprocessedoutfile):
        dirname, filename = os.path.split(os.path.abspath(preprocessedoutfile))
        import json
        with open('data.json', 'r') as json_file:
            data = json.load(json_file)
        var = data.get('var', '')  # 获取键 'var' 的值，如果不存在则默认是空字符串
        mode = data.get('mode', '')  # 获取键 'mode' 的值，如果不存在则默认是空字符串
        # if env['seq-only']:
        #     if env['archive']:
                
        #         # 原目录名
        #         old_dirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
        #         # 新目录名
        #         # swarmdirname = dirname + '/' + filename[:-2] + '.%s.swarm%s/' % (var, env['suffix'])
        #         swarmdirname = dirname + '/' + filename[:-2] + '.%s_%s.swarm%s/' % (var, mode, env['suffix'])
        #         # 修改目录名
        #         if os.path.exists(old_dirname):  # 确保原目录存在
        #             os.rename(old_dirname, swarmdirname)
        #         # swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
        #         shutil.make_archive(swarmdirname, 'tar', swarmdirname)
        #         shutil.rmtree(swarmdirname, True)
        #     # 保存每个变量对应模式对应生成的调度配置字典和消减后的调度配置字典
        #     # 原目录名
        #     shcedulingConfigFile_dirname = dirname +  '/schedulingSeqConfig%s.json' % env['suffix']
        #     reducedConfigFile_dirname = dirname + '/reducedConfig%s.json' % env['suffix']
        #     SSR_Runtime_dirname = dirname + '/SSR_Runtime%s.json' % env['suffix']
        #     # 新目录名
        #     new_shcedulingConfigFile_dirname = dirname + '/%s_%s_schedulingSeqConfig%s.json' % (var, mode, env['suffix'])
        #     new_reducedConfigFile_dirname = dirname + '/%s_%s_reducedConfig%s.json' % (var, mode, env['suffix'])
        #     new_SSR_Runtime_dirname = dirname + '/%s_%s_SSR_Runtime%s.json' % (var, mode, env['suffix'])
        #     if os.path.exists(shcedulingConfigFile_dirname):  # 确保原目录存在
        #         os.rename(shcedulingConfigFile_dirname, new_shcedulingConfigFile_dirname)
        #     if os.path.exists(reducedConfigFile_dirname):  # 确保原目录存在
        #         os.rename(reducedConfigFile_dirname, new_reducedConfigFile_dirname)    
        #     if os.path.exists(SSR_Runtime_dirname):  # 确保原目录存在
        #         os.rename(SSR_Runtime_dirname, new_SSR_Runtime_dirname)            
        #     sys.exit(0)
        # 保存每个变量对应模式对应生成的调度配置字典和消减后的调度配置字典
        # 原目录名
        shcedulingConfigFile_dirname = dirname +  '/schedulingSeqConfig%s.json' % env['suffix']
        reducedConfigFile_dirname = dirname + '/reducedConfig%s.json' % env['suffix']
        SSR_Runtime_dirname = dirname + '/SSR_Runtime%s.json' % env['suffix']
        # 新目录名
        new_shcedulingConfigFile_dirname = dirname + '/%s_%s_schedulingSeqConfig%s.json' % (var, mode, env['suffix'])
        new_reducedConfigFile_dirname = dirname + '/%s_%s_reducedConfig%s.json' % (var, mode, env['suffix'])
        new_SSR_Runtime_dirname = dirname + '/%s_%s_SSR_Runtime%s.json' % (var, mode, env['suffix'])
        if os.path.exists(shcedulingConfigFile_dirname):  # 确保原目录存在
            os.rename(shcedulingConfigFile_dirname, new_shcedulingConfigFile_dirname)
        if os.path.exists(reducedConfigFile_dirname):  # 确保原目录存在
            os.rename(reducedConfigFile_dirname, new_reducedConfigFile_dirname)    
        if os.path.exists(SSR_Runtime_dirname):  # 确保原目录存在
            os.rename(SSR_Runtime_dirname, new_SSR_Runtime_dirname) 

def analysisSwarmSub(env, preprocessedoutfile, logger, realstarttime):

    if env['sequential-analysis']:    # Sequential analysis mode
        logger.record("Sequential analysis\n")
        seqoutfilelist, result = translator_handler.callTranslatorSwarmSub(env, preprocessedoutfile, logger)
        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)
        if env['seq-only']:
            sys.exit(0)
        # Debug, override initial time out
        env['timeout'] = max(env['timelimit'], env['initial-timeout'])
        backend_handler.callBackendSwarmSA(env, seqoutfilelist, realstarttime, logger)
        if not env['keep-files']:
            for f in seqoutfilelist:
                try:
                    os.remove(f)
                except os.error:
                    pass
        logger.writelog()
        logger.savereport()
        # sys.exit(0)  # Successfully return # 注释掉，因为要检测mode.txt中多个变量个模式
    else:
        """
            METHOD 2: sequentialization + swarm technique
        """
        ''' 3. Call TRANSLATOR and save the files as '_cs_......'
        '''
        seqoutfilelist, result = translator_handler.callTranslatorSwarmSub(env, preprocessedoutfile, logger)

        if not result:   # Sequentialization unsuccessful
            overalltime = time.time() - realstarttime
            if env['singlefile']:
                backend_handler.printStats(env['input'], 'REJECT', overalltime)
            else:
                backend_handler.printStats('<multiple files>', 'REJECT', overalltime)
            sys.exit(2)

        if env['seq-only']:
            sys.exit(0)

        ''' 4. Call BACKEND on _cs_....... files
        '''
        backend_handler.callBackendSwarm(env, seqoutfilelist, realstarttime, logger)

        if env['archive']:
            dirname, filename = os.path.split(os.path.abspath(preprocessedoutfile))
            swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
            shutil.make_archive(swarmdirname, 'tar', swarmdirname)
            shutil.rmtree(swarmdirname, True)

        logger.writelog()
        logger.savereport()
        # sys.exit(0)  # Successfully return # 注释掉，因为要检测mode.txt中多个变量个模式，否则只检测第一个

def _missing_swarm_instance_list(exc):
    # After schedule reduction and tile filtering, instance generation can
    # finish without writing swarm_instances.list. That is not a task failure.
    name = getattr(exc, 'filename', None) or ''
    text = str(exc)
    return getattr(exc, 'errno', None) == 2 and (
        str(name).endswith('swarm_instances.list') or 'swarm_instances.list' in text
    )


def combinedAnalysis(env, preprocessedoutfile, logger, realstarttime, srcDir):
    logger.setInputFile(preprocessedoutfile[:-2])  # strip out .c
    ModeInfo = {'mode': '', 'type': '', 'globalVariable': '', 'isMt': env['isMt']} 
    # abstract = "\nSVPCheck: %s\t SchedulingSeqReduction: %s\tLoopAbstraction: %s\tLabelReduction: %s\tSlice: %s\t\n\n" % (env['svp'], env['useSSR'], env['useLA'], env['useLR'], env['useSlice'])
    # print(abstract)

    if not env['svp']:
        reset_memory_peaks(env)
        with open("modules/data/modefile", 'wb') as modefile:
            pickle.dump(ModeInfo, modefile)

        if env['analysis-mode'] == 'normal':
            if env['funcPartition'] and not env['subScheduler']:
                analysisSwarm(env, preprocessedoutfile, logger, realstarttime)
            elif env['funcPartition'] and env['subScheduler']:
                analysisSwarmSubFunc(env, preprocessedoutfile, logger, realstarttime)
            elif not env['funcPartition'] and env['subScheduler']:
                analysisSwarmSub(env, preprocessedoutfile, logger, realstarttime)
            else:
                translator_handler.callTranslatorNormal(env, preprocessedoutfile, logger)
        print_memory_summary(env)

    else:
        modeConfig = srcDir + "/mode.txt"
        with open(modeConfig, 'r') as src:
            lines = (src.read().strip()).split('\n')
            q = 0
            while q < len(lines):
                # print(lines[q]) # eg. int svp_simple_001_001_global_array[9999] wrw
                l = lines[q].split(" ")
                if len(l) < 3 or lines[q].strip().startswith("//"):
                    q += 1
                    continue
                ModeInfo['mode'] = l[2]
                ModeInfo['type'] = l[0]
                ModeInfo['globalVariable'] = l[1]
                with open("modules/data/modefile", 'wb') as modefile:
                    pickle.dump(ModeInfo, modefile)

                # Use per-task start time so each mode.txt line is timed independently.
                taskstarttime = time.time()
                reset_memory_peaks(env)
                print("SVPCheck var: %s\tpattern: %s\n" % (ModeInfo['globalVariable'], ModeInfo['mode']))

                if env['analysis-mode'] == 'normal' and not env['funcPartition'] and not env['subScheduler']:
                    print("Normal Analysis for Atomicity Violations")
                    translator_handler.callTranslatorNormal(env, preprocessedoutfile, logger)

                elif env['analysis-mode'] == 'swarm':
                    if not env['funcPartition'] and not env['subScheduler']:
                        translator_handler.callTranslatorNormal(env, preprocessedoutfile, logger)
                    elif env['funcPartition'] and env['subScheduler']:
                        print("Swarm: Context-Bounded + Function Partitioning")
                        try:
                            if env['seq-only']:
                                analysisSwarmSubFuncSeqOnly(env, preprocessedoutfile, logger, taskstarttime)
                            else:
                                analysisSwarmSubFunc(env, preprocessedoutfile, logger, taskstarttime)
                        except IOError as e:
                            if not _missing_swarm_instance_list(e):
                                raise
                            warn_time = time.time()
                            print("[no_sequential_program] var=%s pattern=%s start=%.3f warn=%.3f elapsed=%.3f" % (
                                ModeInfo['globalVariable'], ModeInfo['mode'],
                                taskstarttime, warn_time, warn_time - taskstarttime))
                            print('===================================================')
                            print('Cannot found bugs in this configuration')
                            print('TRUE, %.2f s' % (warn_time - taskstarttime))
                            print("[task_time] var=%s pattern=%s start=%.3f end=%.3f elapsed=%.3f" % (
                                ModeInfo['globalVariable'], ModeInfo['mode'],
                                taskstarttime, warn_time, warn_time - taskstarttime))
                            sys.stdout.flush()
                            try:
                                renameFile(env, preprocessedoutfile)
                            except Exception as rename_error:
                                print("An error occurred:%s" % rename_error)
                            q += 1
                            continue
                        end_time = time.time()
                        print("[task_time] var=%s pattern=%s start=%.3f end=%.3f elapsed=%.3f" % (
                            ModeInfo['globalVariable'], ModeInfo['mode'],
                            taskstarttime, end_time, end_time - taskstarttime))
                        sys.stdout.flush()
                    elif env['subScheduler'] and not env['funcPartition']:
                        print("Swarm: Context-Bounded Only")
                        analysisSwarmSub(env, preprocessedoutfile, logger, taskstarttime)
                    elif env['funcPartition'] and not env['subScheduler']:
                        print("Swarm: Function Partitioning Only")
                        analysisSwarm(env, preprocessedoutfile, logger, taskstarttime)
                    else:
                        print("Please set the parameters for detection correctly")
                        sys.exit(0)
                                # 读取 data.json 文件
                else:
                    usage(cmd, "error: incorrect analysis method - %s" % env['analysis-mode'], showHelp=False)
                    sys.exit(2)
                print_memory_summary(env)
                q += 1

def simulateDistributedAnalysis(env, program_list, logger):
    seqfileList, ok = translator_handler.step5GetFileListNormal(program_list)
    realstarttime = time.time()

    if ok:   
        reset_memory_peaks(env)
        print("Starting backend analysis...")
        backend_handler.callBackendSwarm(env, seqfileList, realstarttime, logger)
        print_memory_summary(env)
        # 记录完成时间
        overalltime = time.time() - realstarttime
        print("Backend analysis completed. Total time: %.2f seconds" % overalltime)

def main(args):
    ''' 1. 解析命令行选项
    '''
    cmd = args[0]
    shortopts = "i:h:v:u:r:I:o:b:d:msu:w:f:U:t:T:M:Yc:AE:l:p:L:a:"
    longopts = ["help", "version", "input=", "unwind=", "rounds=", "exeNum=", "contexts=", "cores=", "SVP", "LA", "Slice", "PPR", "debug", "cseqparallel", "subScheduler", "SSR", "tileFilter", "tileFilterMode=", "funcPartition",
    "cex", "cex-backend", "cil", "default-include", "verbose",
    "analysis-mode=", "include-dir=", "output=", "backend=", "depth=",
    "extra-args=", "mallocscanfail", "error-label=", "error-func=", "sv-comp",
    "softunwindbound", "while-unwind=", "for-unwind=", "soft-unwind-max=",
                "unwind-while=", "unwind-for=", "unwind-for-max=",
                "max-threads=", "rounds=", "timelimit=", "memorylimit=", "contextswitch",
                "configFile=", "automatic", "execution-mode", "window-length=", "picked-window=",
                "instances-limit=", "backend-path=", "path-backend=", "preprocessed", "chain=",
                "timeout=", "generate-limit=",
                "soft-limit=", "sequential-analysis", "iterations=", "stats", "strategy=",
                "candidate=", "keep-files", "hard-limit=", "lowerbound=",
                "parallel-generator", "generators=", "initial-iteration", "descFile=", "mode=",
                "cluster-jobs", "workers=", "type=", "workerID=", "keep-logs", "save-results",
                "oResFile=", "dOption=", "dl=", "du=", "dtl=", "dtu=", "dfl=", "dfu=", "dul=",
                "duu=", "dol=", "dou=", "iResFile=", "pOption=", "pl=", "pu=", "ptl=", "ptu=",
                "pfl=", "pfu=", "pul=", "puu=", "pol=", "pou=", "no-dividing", "iter-id=",
                "clang-path=", "seq-only", "domain=", "list-backends",
                "main-argc=", "main-argv=", "deadlock", "force-chain", "incremental",
                "produce-reduce", "minimum-bits=", "maximum-bits=", "keepstaticarray",
                "donotcheckvisiblepointer",
                "no-robin", "explode-pc", "oil=", "sched=", "suffix=",
                "no-archive", "no-keep-logs", "no-keep-files", "config-only",
                "swarm-translator=", "scatter", "shifted-window", "no-random",
                "wmm", "wmm-p=", "wmm-l=", "wmm-shifted-window",
                "percentage", "window-percent=", "skip-thread=", "exit-on-error",
                "stop-on-fail", "svcomp", "start-sample=",
                "bounds-check", "div-by-zero-check", "pointer-check",
                "memory-leak-check", "signed-overflow-check", "unsigned-overflow-check",
                "float-overflow-check", "nan-check", "no-simplify", "refine-arrays",
                 "seq-program-list="] 
    try:
        opts, nonopts = getopt.gnu_getopt(args[1:], shortopts, longopts)
    except getopt.GetoptError as err:
        usage(cmd, "error: " + str(err))
        sys.exit(2)

    # 检查是否有输入参数
    if not opts and not nonopts:
        usage(cmd, "Warning: No command line arguments provided. Please provide necessary options.", showHelp=True)

    # Environment for CSeq
    env = {}

    env['inputfile'] = ""
    env['unwind'] = 1
    env['rounds'] = 1
    env['exeNum'] = 1
    env['contexts'] = 0 # for subScheduler
    env['cores'] = 4  # for subScheduler
    env['mtFile'] = ""
    env['isMt'] = True
    env['svp'] = False
    env['useLA'] = False
    env['useSlice'] = False
    env['useLR'] = False
    env['debug'] = False
    env['cseqparallel'] = False
    env['subScheduler'] = False
    env['useSSR'] = False
    env['useTileFilter'] = False
    env['tileFilterMode'] = 'afs'
    env['funcPartition'] = False

    env['cbmcTimeSum'] = 0
    env['modulesTimeSum'] = 0
    env['peak-gen-kb'] = 0
    env['peak-verify-kb'] = 0

    env['seq-program-list'] = "" #顺序程序路径


    # verismart
    env['cex'] = False
    env['witness'] = ""
    env['cex-backend'] = False
    env['cil'] = False
    env['debug'] = False
    env['default-include'] = False
    env['verbose'] = False
    env['produce-reduce'] = False
    env['minimum-bits'] = 4
    env['maximum-bits'] = 8
    env['analysis-mode'] = 'swarm'
    env['seq-only'] = False
    env['include-dir'] = []  # multiple include directory
    env['outputfile'] = ''
    env['depth'] = 0
    env['extra-args'] = ''
    env['domain'] = 'default'
    env['backend'] = 'cbmc'   # default is CBMC
    env['backend-path'] = ''
    env['clang-path'] = ''
    env['mallocscanfail'] = False
    env['main-argc'] = 1
    env['main-argv'] = 'program'
    env['error-label'] = 'ERROR'  # Default
    env['sv-comp'] = False
    env['svcomp'] = False
    # Properties check
    env['deadlock'] = False
    env['keepstaticarray'] = False
    env['donotcheckvisiblepointer'] = False
    env['robin'] = True
    env['explode-pc'] = False
    # Unwind bound
    env['softunwindbound'] = False
    env['whileunwind'] = 0
    env['forunwind'] = 0
    env['soft-unwind-max'] = 0
    # Threads and rounds
    env['max-threads'] = 0
    env['timelimit'] = 3600
    env['memorylimit'] = -1   # no limit
    env['preprocessed'] = False
    env['headerfile'] = ''
    env['chain'] = ''
    env['force-chain'] = False
    # Swarm things
    env['showcs'] = False   # Show number of context switches for each thread
    env['configFile'] = ''
    env['generate-limit'] = 0
    env['automatic'] = False
    env['incremental'] = False
    env['execution-mode'] = 'sequential'
    env['window-length'] = -1
    env['picked-window'] = -1
    env['instances-limit'] = 0
    env['soft-limit'] = 0
    env['hard-limit'] = 0
    env['initial-timeout'] = 1800
    env['parallel-generator'] = False
    env['generators'] = 4
    env['sequential-analysis'] = False
    env['iterations'] = 4
    env['strategy'] = 'quarter'
    env['lowerbound'] = 500
    env['stats'] = False
    env['candidate'] = 'all'
    env['keep-files'] = True
    env['keep-logs'] = True

    env['initial-iteration'] = False
    env['descFile'] = ''
    env['mode'] = 'B'
    env['cluster-jobs'] = False
    env['workers'] = 1
    env['workerID'] = 0
    env['type'] = "safe"

    env['save-results'] = True
    env['oResFile'] = ''
    env['dOption'] = ''
    env['dl'] = 0
    env['du'] = 3600
    env['dtl'] = -1
    env['dtu'] = -1
    env['dfl'] = -1
    env['dfu'] = -1
    env['dul'] = -1
    env['duu'] = -1
    env['dol'] = -1
    env['dou'] = -1
    env['iResFile'] = ''
    env['pOption'] = 'f'
    env['pl'] = 0
    env['pu'] = 3600
    env['ptl'] = -1
    env['ptu'] = -1
    env['pfl'] = -1
    env['pfu'] = -1
    env['pul'] = -1
    env['puu'] = -1
    env['pol'] = -1
    env['pou'] = -1
    env['no-dividing'] = False
    env['iter-id'] = 0

    # RTOS
    env['oil'] = ''                 # OIL description file
    env['sched'] = 'default'        # Scheduling type
    env['suffix'] = ''              # suffix for swarm directory
    env['archive'] = True           # suffix for swarm directory
    env['config-only'] = False      # only generate configuration files
    env['swarm-translator'] = ''      # only generate configuration files
    env['scatter'] = False          # scatter context switch points
    env['shifted-window'] = False

    # wmm
    env['wmm'] = False
    env['wmm-p'] = -1
    env['wmm-l'] = -1
    env['wmm-double'] = False

    env['percentage'] = False
    env['window-percent'] = -1

    env['skip-thread'] = {}
    env['exit-on-error'] = False
    env['stop-on-fail'] = False
    env['no-random'] = False
    env['start-sample'] = 0

    # For cbmc backend
    env['bounds-check'] = False
    env['div-by-zero-check'] = False
    env['pointer-check'] = False
    env['memory-leak-check'] = False
    env['signed-overflow-check'] = False
    env['unsigned-overflow-check'] = False
    env['float-overflow-check'] = False
    env['nan-check'] = False
    env['no-simplify'] = False
    env['refine-arrays'] = False

    # subScheduler_provide追踪是否提供了subScheduler参数
    subScheduler_provided = False

    # Logger for reporting result
    logger = log_handler.Logger()
    # record command line
    logger.logging(' '.join(args), 0)
    logger.record(' '.join(args) + '\n')


    for o, a in opts:
        if o in ["--input", "-i"]:
            if not os.path.isabs(a):
                a = os.getcwd() + "/" + a
            env['inputfile'] = a
        elif o in ("-h", "--help"):
            usage(cmd, '')
            sys.exit(0)
        elif o in ("-v", "--version"):
            print(VERSION) 
            sys.exit(0)
        elif o in ['--seq-program-list']:
            env['seq-program-list'] = a
        elif o in ["--unwind", "-u"]:
            env['unwind'] = int(a)
        elif o in ["--rounds", "-r"]:
            env['rounds'] = int(a)
        elif o in ["--exeNum"]: #执行次数，ISR
            try:
                exe_num_val = int(a)
                if exe_num_val >= 1:
                    env['exeNum'] = exe_num_val
                else:
                    raise ValueError("Warning: exeNum must be an integer greater than or equal to 1")
            except ValueError as e:
                print("Error: {}".format(e))
                sys.exit(2)
        elif o in ["--subScheduler"]: 
            env['subScheduler'] = True  # add by zy
            subScheduler_provided = True  # 标记subScheduler已提供
        elif o in ["--contexts"]:
            try:
                contexts_val = int(a)
                if contexts_val >= 3:
                    env['contexts'] = contexts_val
                else:
                    raise ValueError("Warning: when using --subScheduler, contexts must be an integer greater than or equal to 3")

            except ValueError as e:
                print("Error: {}".format(e))
                sys.exit(2)
        elif o in ["--cores"]:
            try: 
                cores_val = int(a)
                if cores_val >= 1:
                    env['cores'] = cores_val
                else:
                    raise ValueError("cores must be an integer greater than or equal to 1")
            except ValueError as e:
                print("Error: {}".format(e))
                sys.exit(2)
        elif o in ["--SVP"]:
            env['svp'] = True
        elif o in ["--LA"]:
            env['useLA'] = True
        elif o in ["--Slice"]:
            env['useSlice'] = True
        elif o in ["--PPR"]:
            env['useLR'] = True
        elif o in ["--debug"]:
            env['debug'] = True
        elif o in ["--cseqparallel"]:
            env['cseqparallel'] = False # add by zy
        elif o in ["--SSR"]:
            if subScheduler_provided:
                env['useSSR'] = True  # 只有当subScheduler提供时，才能设置SSR为True
            else:
                env['useSSR'] = False # 如果subScheduler没有提供，则设置SSR为False
                # print("Warning: SSR is ignored because subScheduler is not provided.")
        elif o in ["--tileFilter"]:
            env['useTileFilter'] = True
        elif o in ["--tileFilterMode"]:
            if a not in ("afs", "bfs"):
                usage(cmd, "error: --tileFilterMode must be afs or bfs", showHelp=False)
                sys.exit(2)
            env['tileFilterMode'] = a
        elif o in ["--funcPartition"]:
            env['funcPartition'] = True
        elif o in ("-C", "--cex"):
            env['cex'] = True
        elif o in ("--cex-backend",):
            env['cex-backend'] = True
        elif o in ("--witness",):
            env['witness'] = a
        elif o in ("-D", "--debug"):
            env['debug'] = True
        elif o in ("--cil",):
            env['cil'] = True
        elif o in ("--default-include",):
            env['default-include'] = True
        elif o in ("-V", "--verbose"):
            env['verbose'] = True
        elif o in ("-S", "--analysis-mode"):
            env['analysis-mode'] = a
        elif o in ("-I", "--include-dir"):
            env['include-dir'].append(a)
        elif o in ("-o", "--output"):
            env['outputfile'] = a
        elif o in ("-b", "--backend"):
            env['backend'] = a
        elif o in ("--backend-path", "--path-backend"):
            env['backend-path'] = a
        elif o in ("--seq-only",):
            env['seq-only'] = True
        elif o in ("--deadlock",):
            env['deadlock'] = True
        elif o in ("--keepstaticarray",):
            env['keepstaticarray'] = True
        elif o in ("--donotcheckvisiblepointer",):
            env['donotcheckvisiblepointer'] = True
        elif o in ("--no-robin",):
            env['robin'] = False
        elif o in ("--explode-pc",):
            env['explode-pc'] = True
        elif o in ("--clang-path",):
            env['clang-path'] = a
        elif o in ("--produce-reduce",):
            env['produce-reduce'] = True
        elif o in ("--minimum-bits",):
            env['minimum-bits'] = int(a)
        elif o in ("--maximum-bits",):
            env['maximum-bits'] = int(a)
        elif o in ("-d", "--depth"):
            env['depth'] = int(a)
        elif o in ("-m", "--mallocscanfail"):
            env['mallocscanfail'] = True
        elif o in ("--main-argc",):
            env['main-argc'] = int(a)
        elif o in ("--main-argv",):
            env['main-argv'] = a
        elif o in ("-a", "--extra-args",):
            env['extra-args'] = a
        elif o in ("--list-backends",):
            print ("List of supported backends in VeriSmart:")
            print ("cbmc, esbmc, llbmc, klee, interproc, concurinterproc, framac, pagai, impara, 2ls, seahorn")
            sys.exit(0)
        elif o in ("--domain",):
            env['domain'] = a
        elif o in ("--error-label",):
            env['error-label'] = a
        elif o in ("--error-func",):
            env['error-label'] = a
        elif o in ("--sv-comp",):
            env['sv-comp'] = True
        elif o in ("--svcomp",):
            env['svcomp'] = True
        elif o in ("--preprocessed",):
            env['preprocessed'] = True
        elif o in ("--chain",):
            env['chain'] = a
            if env['chain'] == 'unroller':
                env['seq-only'] = True
        elif o in ("--force-chain",):
            env['force-chain'] = True
        elif o in ("-s", "--softunwindbound"):
            env['softunwindbound'] = True
        elif o in ("-w", "--while-unwind", "--unwind-while"):
            env['whileunwind'] = int(a)
        elif o in ("-f", "--for-unwind", "--unwind-for"):
            env['forunwind'] = int(a)
        elif o in ("-U", "--soft-unwind-max", "--unwind-for-max"):
            env['soft-unwind-max'] = int(a)
        elif o in ("-t", "--max-threads"):
            env['max-threads'] = int(a)
        elif o in ("-T", "--timelimit"):
            env['timelimit'] = int(a)
        elif o in ("-M", "--memorylimit"):
            env['memorylimit'] = int(a)
        elif o in ("-Y", "--contextswitch"):
            env['showcs'] = True
        elif o in ("-c", "--configFile"):
            env['configFile'] = a
        elif o in ("-A", "--automatic"):
            env['automatic'] = True
        elif o in ("-E", "--execution-mode"):
            env['execution-mode'] = a
        elif o in ("--incremental",):
            env['incremental'] = True
        elif o in ("-l", "--window-length"):
            env['window-length'] = int(a)
        elif o in ("-p", "--picked-window"):
            env['picked-window'] = int(a)
        elif o in ("-L", "--instances-limit"):
            env['instances-limit'] = int(a)
        elif o in ("--generate-limit",):
            env['generate-limit'] = int(a)
        elif o in ("--soft-limit",):
            env['soft-limit'] = int(a)
        elif o in ("--hard-limit",):
            env['hard-limit'] = int(a)
        elif o in ("--timeout",):
            env['initial-timeout'] = int(a)
        elif o in ("--sequential-analysis",):
            env['sequential-analysis'] = True
        elif o in ("--parallel-generator",):
            env['parallel-generator'] = True
        elif o in ("--generators",):
            env['generators'] = int(a)
        elif o in ("--iterations",):
            env['iterations'] = int(a)
        elif o in ("--strategy",):
            env['strategy'] = a
        elif o in ("--stats",):
            env['stats'] = True
        elif o in ("--lowerbound",):
            env['lowerbound'] = int(a)
        elif o in ("--keep-files",):
            env['keep-files'] = True
        elif o in ("--no-keep-files",):
            env['keep-files'] = False
        elif o in ("--keep-logs",):
            env['keep-logs'] = True
        elif o in ("--no-keep-logs",):
            env['keep-logs'] = False
        elif o in ("--candidate",):
            env['candidate'] = a
        elif o in ("--initial-iteration",):
            env['initial-iteration'] = True
        elif o in ("--descFile",):
            env['descFile'] = a
        elif o in ("--mode",):
            env['mode'] = a
        elif o in ("--cluster-jobs",):
            env['cluster-jobs'] = True
        elif o in ("--workers",):
            env['workers'] = int(a)
        elif o in ("--workerID",):
            env['workerID'] = int(a)
        elif o in ("--type",):
            env['type'] = a
        elif o in ("--save-results",):
            env['save-results'] = True
        elif o in ("--oResFile",):
            env['oResFile'] = a
        elif o in ("--dOption",):
            env['dOption'] = a
        elif o in ("--dl",):
            env['dl'] = int(a)
        elif o in ("--du",):
            env['du'] = int(a)
        elif o in ("--dtl",):
            env['dtl'] = int(a)
        elif o in ("--dtu",):
            env['dtu'] = int(a)
        elif o in ("--dfl",):
            env['dfl'] = int(a)
        elif o in ("--dfu",):
            env['dfu'] = int(a)
        elif o in ("--dul",):
            env['dul'] = int(a)
        elif o in ("--duu",):
            env['duu'] = int(a)
        elif o in ("--dol",):
            env['dol'] = int(a)
        elif o in ("--dou",):
            env['dou'] = int(a)
        elif o in ("--iResFile",):
            env['iResFile'] = a
        elif o in ("--pOption",):
            env['pOption'] = a
        elif o in ("--pl",):
            env['pl'] = int(a)
        elif o in ("--pu",):
            env['pu'] = int(a)
        elif o in ("--ptl",):
            env['ptl'] = int(a)
        elif o in ("--ptu",):
            env['ptu'] = int(a)
        elif o in ("--pfl",):
            env['pfl'] = int(a)
        elif o in ("--pfu",):
            env['pfu'] = int(a)
        elif o in ("--pul",):
            env['pul'] = int(a)
        elif o in ("--puu",):
            env['puu'] = int(a)
        elif o in ("--pol",):
            env['pol'] = int(a)
        elif o in ("--pou",):
            env['pou'] = int(a)
        elif o in ("--no-dividing",):
            env['no-dividing'] = True
        elif o in ("--iter-id",):
            env['iter-id'] = int(a)
        elif o in ("--oil",):
            env['oil'] = a
        elif o in ("--sched",):
            env['sched'] = a
        elif o in ("--suffix",):
            env['suffix'] = a
        elif o in ("--no-archive",):
            env['archive'] = False
        elif o in ("--config-only",):
            env['config-only'] = True
        elif o in ("--swarm-translator",):
            env['swarm-translator'] = a
        elif o in ("--scatter",):
            env['scatter'] = True
        elif o in ("--shifted-window",):
            env['shifted-window'] = True
        elif o in ("--wmm",):
            env['wmm'] = True
        elif o in ("--wmm-p",):
            env['wmm-p'] = int(a)
        elif o in ("--wmm-l",):
            env['wmm-l'] = int(a)
        elif o in ("--wmm-shifted-window",):
            env['wmm-double'] = True
        elif o in ("--percentage",):
            env['percentage'] = True
        elif o in ("--window-percent",):
            env['window-percent'] = int(a)
        elif o in ("--skip-thread",):
            env['skip-thread'][a] = True
        elif o in ("--exit-on-error",):
            env['exit-on-error'] = True
        elif o in ("--stop-on-fail",):
            env['stop-on-fail'] = True
        elif o in ("--no-random",):
            env['no-random'] = True
        elif o in ("--start-sample",):
            env['start-sample'] = int(a)
        elif o in ("--bounds-check",):
            env['bounds-check'] = True
        elif o in ("--div-by-zero-check",):
            env['div-by-zero-check'] = True
        elif o in ("--pointer-check",):
            env['pointer-check'] = True
        elif o in ("--memory-leak-check",):
            env['memory-leak-check'] = True
        elif o in ("--signed-overflow-check",):
            env['signed-overflow-check'] = True
        elif o in ("--unsigned-overflow-check",):
            env['unsigned-overflow-check'] = True
        elif o in ("--float-overflow-check",):
            env['float-overflow-check'] = True
        elif o in ("--nan-check",):
            env['nan-check'] = True
        elif o in ("--no-simplify",):
            env['no-simplify'] = True
        elif o in ("--refine-arrays",):
            env['refine-arrays'] = True
        else:
            assert False, "unhandle options"   

    if subScheduler_provided:
        if env['contexts'] == 0:
            print("Warning: when subScheduler is provided, contexts must be greater than or equal to 1.")
            sys.exit(2)

    # 检查是否需要设置 rounds，当没有设置subScheduler时，必须提供round值
    if not subScheduler_provided and env['rounds'] == "":
        print("Warning: Please set the value of round.")
        sys.exit(2)

    if env['seq-program-list'] != "":
        # 调用验证后端检测提供的顺序程序
        seq_program_list = env['seq-program-list']
        output_log_path= os.path.dirname(seq_program_list)
        # output_log_path= os.path.dirname(os.path.dirname(seq_program_list))
        logFile = os.path.join(output_log_path, "output.log")
        with redirect_stdout_to_file(logFile):
            print('~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~')
            print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))
            # print("CmdArgs: %s" % args) 
            simulateDistributedAnalysis(env, seq_program_list, logger)
    else:

        # 获取并设置源程序优先级信息
        funcInfo = searchAndConvert(env['inputfile'], env)
        if env['debug']:
            print(funcInfo)

        # 设置工作目录 验证文件 创建reslut data目录
        os.chdir(os.getcwd() + "/Cseq")
        verifile = env['inputfile']
        if env['mtFile'] != "":
            verifile = env['mtFile']
        srcDir = verifile[:verifile.rfind('/')]
        # newDir = verifile[:verifile.rfind(".c")] + "_result"
        output_log_path= os.path.dirname(verifile)
        # if not os.path.exists(newDir):
        #     os.makedirs(newDir)
        if not os.path.exists("modules/data"):
            os.makedirs("modules/data")

        # result下创建结果文本
        logFile = output_log_path + "/output.log"

        # data下设置 函数信息 优化选项
        with open("modules/data/dictfile", 'wb') as dictfile:
            pickle.dump(funcInfo, dictfile)
        absOption = {'loopAbs': env['useLA'], 'proSlice': env['useSlice'], 'labelReduc': env['useLR'], 'funcExeNum': env['exeNum'], 'SchedulingSR': env['useSSR'], 'tileFilter': env['useTileFilter'], 'tileFilterMode': env['tileFilterMode']}
        with open("modules/data/absOption", 'wb') as dictfile:
            pickle.dump(absOption, dictfile)

        realstarttime = time.time()    # save wallclock time

        preprocessedoutfile = env['mtFile']
        with redirect_stdout_to_file(logFile):
            print('~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~')
            print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))
            formatted_args = "[%s]" % " ".join(args)
            print("CmdArgs: %s" % formatted_args)
            combinedAnalysis(env, preprocessedoutfile, logger, realstarttime, srcDir)



    # output += 'cbmcTimeSum: %s\n' %env['cbmcTimeSum']
    # output += 'modulesTimeSum: %s\n' %env['modulesTimeSum']





if __name__ == "__main__":
    main(sys.argv[0:])
