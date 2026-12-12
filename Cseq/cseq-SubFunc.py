#!/usr/bin/env python2
#coding=utf-8
import multiprocessing

FRAMEWORK_VERSION = 'CSeq-Wrapper-1.3'

'''
Description:
    - Swarm

TODO:
    -

Changelog:
    2024.10.30  Add schedule configuration

    2017.12.19  Add dump-env option for cex generation
    2016.09.14  Initial version
'''

import exceptions, getopt, glob, importlib, inspect, os.path, re, shutil, sys, time, traceback
from time import gmtime, strftime
from tempfile import NamedTemporaryFile
import pycparser
from pycparser.plyparser import ParseError
import core.config, core.merger, core.module, core.parser, core.utils
import bin.utils, bin.genSchedulerDic
import bin.parallel_workspace as _npw
import copy
import json
import itertools
import subprocess
import modules.lazyseq_parallel
import multiprocessing


CSEQ_ROOT = os.path.dirname(os.path.abspath(__file__))


def _data_file(name):
    return os.path.join(CSEQ_ROOT, 'modules', 'data', name)


def _jar_file(name):
    return os.path.join(CSEQ_ROOT, name)


def _ws_filepathprefix(inputfile, prefix):
    ws = _npw.get_parallel_workspace()
    if ws:
        return os.path.join(os.path.abspath(ws), prefix + os.path.basename(inputfile))
    return core.utils.filepathprefix(inputfile, prefix)


def _workspace_or_input_file(input_dir, filename):
    if _npw.get_parallel_workspace():
        return _npw.artifact_path(filename)
    return os.path.join(input_dir, filename)


def _origin_tag():
    tid = _npw.get_parallel_task_id()
    if tid == 'BOOTSTRAP':
        return 'BOOTSTRAP'
    if tid:
        return 'WORKER:%s' % tid
    return 'SERIAL'


def _load_mode_info_safe():
    info = {'var': 'NA', 'pattern': 'NA'}
    try:
        import pickle
        mode_path = _data_file('modefile')
        with open(mode_path, 'rb') as modefile:
            modedict = pickle.load(modefile)
        info['var'] = modedict.get('globalVariable', 'NA')
        info['pattern'] = modedict.get('mode', 'NA')
    except Exception:
        pass
    return info


def _log_ssr_metric(cseqenv, stage, tsche='NA', rsche='NA', ttile='NA', rtile='NA', sched_key='NA'):
    mode_info = _load_mode_info_safe()
    program_name = os.path.basename(os.path.dirname(os.path.abspath(cseqenv.inputfile)))
    print("SSR_METRIC program=%s var=%s pattern=%s stage=%s TSche=%s RSche=%s TTile=%s RTile=%s schedKey=%s origin=%s" % (
        program_name, mode_info['var'], mode_info['pattern'], stage, tsche, rsche, ttile, rtile, sched_key, _origin_tag()))


def _path_under_workspace_root(path, workspace_root):
    """True if path is under workspace_root (absolute paths, OS-safe)."""
    if not workspace_root:
        return False
    pr = os.path.normcase(os.path.abspath(path))
    wr = os.path.normcase(os.path.abspath(workspace_root))
    sep = os.sep
    if not wr.endswith(sep):
        wr = wr + sep
    return pr.startswith(wr)


# def _log_artifact_write(target_path, func_name, branch_name):
#     print("[artifact-write] origin=%s func=%s branch=%s cwd=%s workspace=%s path=%s" % (
#         _origin_tag(), func_name, branch_name, os.getcwd(), _npw.get_parallel_workspace(),
#         os.path.abspath(target_path)))


class cseqenv:
    cmdline = None      # full command-line
    opts = None         # command-line option-value pairs, e.g. (--input, 'file.c')
    args = None         #
    verbosity = 1       # 23.11.3 add parallel

    params = []         # additional front-end input parameters
    paramIDs = []       # parameters ID only
    paramvalues = {}    # param values indexed by param ID

    debug = False       # verbosity level
    showsymbols = False #

    chainfile = None    # file with the sequence of modules to execute

    inputfile = None    # input source file to process
    includepath = None  # #include path (for source merging)
    outputfile = None   # TODO not implemented yet

    modules = []        # modules (each performing a single code trasformation)
    transforms = 0      # no. of modules executed so far

    maps = []
    lastlinenoinlastmodule = 0
    outputtofiles = []    # map from merged sources (= Merger's output) to original source file

    # swarm
    contextswitch = False
    intervals = {}
    configFile = ''    # 24.10.08 original config file
    schedulingConfigFile = ''   # 24.10.08 add scheduling config file
    partitionFuncConfigFile = ''    # 24.10.08 add partition function config file
    partConfigFile = ''         # parallel worker-only part config file
    premodules = []     # list of premodules of swarm
    aftermodules = []   # list of aftermodule of swarm
    listfile = None   # TODO not implemented yet
    savecommand = {}
    loadcommand = {}

    cachedAftermodules = []
    cachedCseqenvMaps = []
    cachedCseqenvOutputtofiles = []
    cachedCseqenvParamvalues = []

    loopAbs = False
    proSlice = False
    labelReduc = False
    SchedulingSR = False
    tileFilter = False
    tileFilterMode = 'afs'

    bootstrap_only = False
    worker_generate = False

    contexts = 0
    cores = 0
    schedulerList = []
    schedulerListDic = {}
    reducedSchedulingDic ={}
    isCaptureThreadName = False
    # 定义全局字典记录全局变量访问位置（last,first）记录， add by zy 2025.03.05
    global_v_access_records = {}

def getInputParamValue(cseqenv,id):
    if id in cseqenv.paramvalues: return cseqenv.paramvalues[id]
    return None


def parseChainCommand(s):
    ret = {}
    l = s.split()
    for i in l:
        pair = i.split('=')
        if len(pair) != 2:
            print "Load file error (%s):\n" % s
            sys.exit(1)
        ret[pair[0]] = pair[1]

    return ret

def moduleparamusage(p):
    abc = "--%s" % (p.id)
    abc += " <%s>" % p.datatype if p.datatype else ''

    opt = 'optional' if p.optional else ''
    opt += ', ' if p.optional and p.default else ''
    opt += 'default:%s%s%s' % (core.utils.colors.HIGHLIGHT,p.default,core.utils.colors.NO) if p.default else ''
    opt = '(%s)' % opt if len(opt) > 0 else opt

    desc = ('\n    '+' '*26).join([l for l in p.description.split('\n')]) # multiline description

    return "%-26s %s %s" % (abc, desc, opt)


def usage(cmd, errormsg, showhelp=True, detail=False):
    '''
        long help (-H) provides the list of all input and output parameters
        for each module.

        short help (-h) provides only those input parameters
        that must be provided in the command-line

        (i.e. for each module the ones not generated by any of the previous
        modules in the configuration)
    '''

    if showhelp:
        print ""
        print "  CSeq Lazy |  September 2016"
        print ""
        print "Usage: "
        print ""
        print "   %s -h [-l <config>]" % cmd
        print "   %s -i <input.c> [options]" % cmd
        print ""
        print " configuration options: "
        print "   -l,--load=<file>       configuration to use (default:%s%s%s)" % (
        	core.utils.colors.HIGHLIGHT, core.config.defaultswarmchain, core.utils.colors.NO)
        print "   -L,--list-chains       show available configurations"
        print ""
        print " input options:"
        print "   -i,--input=<file>      input filename"
        print "   -I,--include=<path>    include search path (use : as a separator) (default:%s./%s)" % (core.utils.colors.HIGHLIGHT,core.utils.colors.NO)
        print ""

        # Module-specific params for the given chain (or for the default one)
        print " module options:"

        outputparamssofar = []   # used to check which module input params are front-end input
        inputparamssofar = []

        for m in cseqenv.modules + cseqenv.aftermodules:
            if detail:
                print "  [%s]" % m.getname()
                if len(m.inputparamdefs) == len(m.outputparamdefs) == 0: print ''

            try:
                if detail:
                    if len(m.inputparamdefs) > 0: print "     input:"

                for p in m.inputparamdefs:
                    if (p.id not in [q.id for q in outputparamssofar] and
                    p.id not in [q.id for q in inputparamssofar]):
                        inputparamssofar.append(p)
                        print '   '+moduleparamusage(p)
                    elif detail:
                        print '  ('+moduleparamusage(p)+')'

                if detail and len(m.inputparamdefs) > 0: print ''

                if detail:
                    if len(m.outputparamdefs) > 0: print "     output:"

                for p in m.outputparamdefs:
                    outputparamssofar.append(p)
                    if detail:
                        abc = "--%s" % (p.id)
                        print "   %-26s %s" % (abc, p.description)

                if detail and len(m.outputparamdefs) > 0: print ''

            except Exception as e:
                print "Module error '%s':\n%s.\n" % (m.getname(), str(e))
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)

        print ""
        print " swarm options: "
        print "   -Y, --contextswitch        show the number of context switch and exit"
        print ("   -C, --config-swarm-context-bounded<X>      configuration file for swarm translation (context-bounded only)")
        print ("--config-swarm-func-partitioning<X> configuration file for swarm translation (function partitioning)")
        print ("   -Z, --list-instance<X>     list of instances")
        print "   --suffix<X>                suffix for swarm directory"
        print ""
        print " other options: "
        print "   -h, --help                 show help"
        print "   -H, --detailedhelp         show detailed configuration-specific help"
        print "   -v  --version              show version number"
        print ""

    if errormsg:
        print errormsg + '\n'
        sys.exit(1)

    sys.exit(0)


def listmodulechains():
    list = ''
    for filename in glob.glob('modules/*.chain'): list += filename[len('modules/'):-len('.chain')] + ', '
    if list.endswith(', '): list = list[:-2]
    return list

def getISRandPriority():
    with open(_npw.artifact_path('data.json'), 'r') as file:
        data = json.load(file)

    # 删除指定的键
    keys_to_remove = ['age', 'mode', 'var']
    for key in keys_to_remove:
        if key in data:
            del data[key]

    # Keep both naming styles to avoid KeyError between schedulingConfig
    # (e.g. isr_2_0/main_task_0) and data.json (e.g. isr_2/main_task).
    normalized = dict(data)

    try:
        import pickle
        with open(_data_file('dictfile'), 'rb') as dictfile:
            isrdict = pickle.load(dictfile)
        for isr_name, info in isrdict.items():
            try:
                prio = info.getPrio()
            except AttributeError:
                prio = getattr(info, 'prio', None)
            if prio is not None:
                normalized.setdefault(isr_name, prio)
    except (IOError, OSError, AttributeError):
        pass

    for k, v in data.items():
        if k == 'main_task':
            normalized.setdefault('main_task_0', v)
        elif k == 'main_task_0':
            normalized.setdefault('main_task', v)
        elif k.startswith('isr_'):
            if k.endswith('_0'):
                normalized.setdefault(k[:-2], v)
            else:
                normalized.setdefault(k + '_0', v)

    # Generic foo <-> foo_0 aliases (e.g. task_measure_isr / task_measure_isr_0).
    # Also map duplicator's extra _0 suffix (e.g. interrupt_low_isr_0 -> interrupt_low_isr_0_0).
    for k, v in list(normalized.items()):
        if k.endswith('_0'):
            base = k[:-2]
            if base:
                normalized.setdefault(base, v)
            normalized.setdefault(k + '_0', v)
        else:
            normalized.setdefault(k + '_0', v)

    return normalized


def _resolve_sched_key_from_part_key(config_key, schedulingConfig):
    if not schedulingConfig or not isinstance(schedulingConfig, dict):
        return None
    if config_key in schedulingConfig:
        return config_key
    if '_' in config_key:
        suffix = config_key.rsplit('_', 1)[-1]
        if suffix in schedulingConfig:
            return suffix
    return None


def merge_intervals(intervals):
    if not intervals:
        return []
    
    # 按区间起点排序
    sorted_intervals = sorted(intervals, key=lambda x: x[0])
    merged = [sorted_intervals[0]]

    for current in sorted_intervals[1:]:
        last = merged[-1]
        if current[0] <= last[1]:  # 合并区间
            merged[-1] = [last[0], max(last[1], current[1])]
        else:
            merged.append(current)

    return merged
"""
    create_and_merge_intervals根据 occurrences 列表生成区间：
    - 第一个元素生成 [n, n+radius]
    - 中间元素生成 [n-radius, n+radius]
    - 最后一个元素生成 [n-radius, n]
"""
def create_and_merge_intervals(occurrences, radius):
    if not occurrences:
        return []
    
    intervals = []
    first = min(occurrences)  # 获取最小值
    last = max(occurrences)   # 获取最大值

    # 处理第一个元素
    start = occurrences[0]
    a, b = start, min(start + radius, last)  # 确保 b 不超过 last
    intervals.append([a, b])

    # 处理中间元素
    if len(occurrences) > 1:
        for n in occurrences[1:-1]:
            a, b = max(n - radius, first), min(n + radius, last)  # 限制范围
            intervals.append([a, b])

    # 处理最后一个元素
    end = occurrences[-1]
    a, b = max(end - radius, first), end  # 确保 a 不低于 first
    intervals.append([a, b])

    return merge_intervals(intervals)


'''过滤与[first,.][.,.][.,last]等众多区间无交集的函数划分配置'''
def filter_invalid_entries2(outputNewFPConfig, relationshipISRPro, currentschedulingList):
    if not hasattr(cseqenv, "global_v_access_records"):
        return outputNewFPConfig

    v_access_records = cseqenv.global_v_access_records
    # print("v_access_records:", v_access_records)

    # 按优先级从低到高排序（数值越小优先级越低）
    sorted_isrs = sorted(v_access_records.keys(), key=lambda isr: relationshipISRPro.get(isr, float('inf')))

    valid_isr = None
    backup_valid_isr = None  # 用于记录第一个有效但不在调度列表中的 ISR

    for isr in sorted_isrs:
        occurrences = v_access_records[isr]["occurrences"]
        if occurrences and occurrences[0] != occurrences[-1]:
            # 检查是否在调度列表中
            if isr in currentschedulingList:
                valid_isr = isr
                break  # 找到符合条件且存在于列表中的 ISR，直接终止循环
            elif backup_valid_isr is None:
                backup_valid_isr = isr  # 记录第一个有效但不在列表中的 ISR

    # 若不存在符合条件的 ISR，直接返回原始配置
    if valid_isr is None and backup_valid_isr is None:
        # print("未找到符合条件的 ISR，返回原始配置")
        return outputNewFPConfig

    # # 若未找到在调度列表中的 ISR，但存在有效 ISR，则使用备份 ISR
    if valid_isr is None:
        valid_isr = backup_valid_isr
    # print("Selected valid_isr:", valid_isr, "是否在调度列表:", valid_isr in currentschedulingList)

    # 后续原有逻辑（合并区间、过滤配置等）
    min_priority_occurrences = v_access_records[valid_isr]["occurrences"]
    merged_intervals = create_and_merge_intervals(min_priority_occurrences, 1)
    # print("merged_intervals:", merged_intervals)

    def has_intersection(interval1, interval2):
        return not (interval1[1] < interval2[0] or interval2[1] < interval1[0])

    keys_to_remove = []
    for key, value in outputNewFPConfig.items():
        if valid_isr in value:
            is_valid = False
            for config_interval in value[valid_isr]:
                for merged_interval in merged_intervals:
                    if has_intersection(config_interval, merged_interval):
                        is_valid = True
                        break
                if is_valid:
                    break
            if not is_valid:
                keys_to_remove.append(key)

    for key in keys_to_remove:
        del outputNewFPConfig[key]
    # print("filtered outputNewFPConfig:", outputNewFPConfig)

    return outputNewFPConfig


def _tile_is_collapsed_unit(tile):
    return len(tile) == 2 and tile[0] == 1 and tile[1] == 1


'''过滤与[first,last]区间无交集的函数划分配置。
   只在当前 schedulingList 中选择访问过目标变量的流，并取优先级最低的一条。
   该流必须在两个不同语句位置访问过变量，只访问一次的流不能作为删除条件。
   被收成 [[1, 1]] 且该区间盖不住 [first, last] 的流不作为删除条件。'''
def filter_invalid_entries(outputNewFPConfig, relationshipISRPro, schedulingList):
    """根据当前调度中的 v_access_records 过滤掉不符合条件的项"""
    if not hasattr(cseqenv, "global_v_access_records"):
        return outputNewFPConfig
    if not schedulingList:
        return outputNewFPConfig

    v_access_records = cseqenv.global_v_access_records
    scheduled = set(schedulingList)
    candidates = [isr for isr in v_access_records if isr in scheduled]
    if not candidates:
        return outputNewFPConfig

    candidates.sort(key=lambda isr: relationshipISRPro.get(isr, float('inf')))

    def has_intersection(interval1, interval2):
        """判断两个区间是否有交集"""
        return not (interval1[1] < interval2[0] or interval2[1] < interval1[0])

    for isr in candidates:
        record = v_access_records[isr]
        occurrences = record.get("occurrences") or []
        if not occurrences or occurrences[0] == occurrences[-1]:
            continue
        if "first" not in record or "last" not in record:
            continue
        first = record["first"]
        last = record["last"]
        if first is None or last is None:
            continue
        span = (first, last)

        tiles = []
        present = False
        for value in outputNewFPConfig.values():
            if isr not in value:
                continue
            present = True
            tiles.extend(value[isr])
        if not present or not tiles:
            continue

        only_collapsed = all(_tile_is_collapsed_unit(tile) for tile in tiles)
        if only_collapsed and not any(has_intersection(tile, span) for tile in tiles):
            continue

        keys_to_remove = []
        for key, value in outputNewFPConfig.items():
            if isr in value:
                for interval in value[isr]:
                    if has_intersection(span, interval):
                        break
                else:
                    keys_to_remove.append(key)
        for key in keys_to_remove:
            del outputNewFPConfig[key]
        return outputNewFPConfig

    return outputNewFPConfig

'''
    add by zy
    根据输入输出新的函数划分配置
    generate instances for context-bounded + function partioning (call cseq-subScheduler.py)
    2024-11-15 修改function partitioning的配置文件来匹配context-bonded中调度的配置
    例如 {“1”: {main_task_0, isr_1_0}} (原来程序中有一个主任务和两个ISR), 代码行数依次是200,50,50
    对应键值“1”这样的调度, 修改后应该是类似main_task_0[10, 20], isr_1_0[1, 1], 即只划分main_task_0, 不划分isr_1_0中的代码(局部最高优先级)
'''
def generateNewFPConfig(partitionFuncConfig, schedulingConfig, c):
    schedulingList = schedulingConfig[c]
    # print(schedulingList)
    
    # 第一步：获取 schedulingFuncSet 和 schedulingISRSet
    schedulingFuncSet = set(schedulingList)
    schedulingISRSet = schedulingFuncSet - {'main_task_0'}
    # print("schedulingISRSet:", schedulingISRSet)
    allPriority = getISRandPriority()
    # print(allPriority)

    # 线程优先级关系
    # relationshipISRPro = {}
    relationshipISRPro = getISRandPriority()
    # print(relationshipISRPro)
    relationshipISRPro = {k: v for k, v in relationshipISRPro.items() if k != 'main_task_0'}
    ISRset = set(relationshipISRPro.keys())

    # 计算 noschedulingISRSet
    noschedulingISRSet = ISRset - schedulingISRSet

    # 第二步：修改 partitionFuncConfig 生成 newConfig
    newConfig = {}
    for key, value in partitionFuncConfig.items():
        modified_value = {}
        for sub_key, sub_value in value.items():
            if sub_key in noschedulingISRSet:
                modified_value[sub_key] = [[1, 1]]
            elif sub_key in schedulingISRSet:
                if len(schedulingISRSet) == 1:
                    modified_value[sub_key] = [[1, 1]]
                elif len(schedulingISRSet) >= 2:
                    # 获取 schedulingISRSet 中其他元素的优先级
                    other_priorities = [
                        relationshipISRPro[sk] for sk in schedulingISRSet if sk != sub_key
                    ]
                    if relationshipISRPro[sub_key] > max(other_priorities):
                        modified_value[sub_key] = [[1, 1]]
                    else:
                        modified_value[sub_key] = sub_value
            else:
                modified_value[sub_key] = sub_value
        newConfig[key] = modified_value

    # print("newConfig:", newConfig)

    # 第三步：去除 newConfig 中重复的值，形成 newFPConfig
    unique_values = set()
    outputNewFPConfig = {}
    for key, value in newConfig.items():
        # 将字典转换为不可变序列以便于比较
        value_tuple = tuple((k, tuple(map(tuple, v))) for k, v in sorted(value.items()))
        if value_tuple not in unique_values:
            unique_values.add(value_tuple)
            outputNewFPConfig[key] = value

    # print("outputNewFPConfig:", outputNewFPConfig)
    
    ttile_count = len(outputNewFPConfig)

    # 过滤掉不符合条件的项 tile selection filter
    before_filter_time = time.time()
    tile_filter_mode = getattr(cseqenv, 'tileFilterMode', 'afs')
    if tile_filter_mode == 'bfs':
        outputNewFPConfig = filter_invalid_entries(outputNewFPConfig, allPriority, schedulingList)
    elif tile_filter_mode == 'afs':
        outputNewFPConfig = filter_invalid_entries2(outputNewFPConfig, allPriority, schedulingList)
    else:
        print("error: tileFilterMode must be afs or bfs")
        sys.exit(2)
    after_filter_time = time.time()
    _ft_delta = after_filter_time - before_filter_time
    print ("filter_time: %0.3f" % _ft_delta)
    print ("SSR_TILE_FILTER_TIME seconds=%.6f" % _ft_delta)

    rtile_count = len(outputNewFPConfig)
    cseqenv.last_tile_metric = {'sched_key': str(c), 'ttile': ttile_count, 'rtile': rtile_count}
    _log_ssr_metric(
        cseqenv,
        'tile_per_schedule',
        tsche=getattr(cseqenv, 'metric_tsche', 'NA'),
        rsche=getattr(cseqenv, 'metric_rsche', 'NA'),
        ttile=ttile_count,
        rtile=rtile_count,
        sched_key=str(c)
    )

        
    return outputNewFPConfig

'''
    无tile selection筛选
'''
def generateNewFPConfigNofilter(partitionFuncConfig, schedulingConfig, c):
    schedulingList = schedulingConfig[c]
    # print(schedulingList)
    
    # 第一步：获取 schedulingFuncSet 和 schedulingISRSet
    schedulingFuncSet = set(schedulingList)
    schedulingISRSet = schedulingFuncSet - {'main_task_0'}
    # print("schedulingISRSet:", schedulingISRSet)
    allPriority = getISRandPriority()
    # print(allPriority)

    # 线程优先级关系
    # relationshipISRPro = {}
    relationshipISRPro = getISRandPriority()
    # print(relationshipISRPro)
    relationshipISRPro = {k: v for k, v in relationshipISRPro.items() if k != 'main_task_0'}
    ISRset = set(relationshipISRPro.keys())

    # 计算 noschedulingISRSet
    noschedulingISRSet = ISRset - schedulingISRSet

    # 第二步：修改 partitionFuncConfig 生成 newConfig
    newConfig = {}
    for key, value in partitionFuncConfig.items():
        modified_value = {}
        for sub_key, sub_value in value.items():
            if sub_key in noschedulingISRSet:
                modified_value[sub_key] = [[1, 1]]
            elif sub_key in schedulingISRSet:
                if len(schedulingISRSet) == 1:
                    modified_value[sub_key] = [[1, 1]]
                elif len(schedulingISRSet) >= 2:
                    # 获取 schedulingISRSet 中其他元素的优先级
                    other_priorities = [
                        relationshipISRPro[sk] for sk in schedulingISRSet if sk != sub_key
                    ]
                    if relationshipISRPro[sub_key] > max(other_priorities):
                        modified_value[sub_key] = [[1, 1]]
                    else:
                        modified_value[sub_key] = sub_value
            else:
                modified_value[sub_key] = sub_value
        newConfig[key] = modified_value

    # print("newConfig:", newConfig)

    # 第三步：去除 newConfig 中重复的值，形成 newFPConfig
    unique_values = set()
    outputNewFPConfig = {}
    for key, value in newConfig.items():
        # 将字典转换为不可变序列以便于比较
        value_tuple = tuple((k, tuple(map(tuple, v))) for k, v in sorted(value.items()))
        if value_tuple not in unique_values:
            unique_values.add(value_tuple)
            outputNewFPConfig[key] = value
        
    return outputNewFPConfig


def _generate_fp_config(partitionFuncConfig, schedulingConfig, c):
    if cseqenv.tileFilter:
        return generateNewFPConfig(partitionFuncConfig, schedulingConfig, c)
    return generateNewFPConfigNofilter(partitionFuncConfig, schedulingConfig, c)


def generate(env, config, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile):
    localEnv = copy.deepcopy(env)
    # Restore cache
    try:
        localEnv.aftermodules = copy.deepcopy(env.cachedAftermodules)
        localEnv.maps = copy.deepcopy(env.cachedCseqenvMaps)
        localEnv.outputtofiles = copy.deepcopy(env.cachedCseqenvOutputtofiles)
        localEnv.paramvalues = copy.deepcopy(env.cachedCseqenvParamvalues)

    except copy.error as e:
        raise e

    localEnv.intervals = config[c]
    swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, c)
    temporaryfile = NamedTemporaryFile()
    # print swarmseqfile
    # print("Hello! This is generate in cseq-subScheduler.py")
    # Set environment for pre-module if applicable

    for item in localEnv.savecommand:
        if localEnv.savecommand[item] == 'tempfile':
            localEnv.paramvalues[item] = temporaryfile.name
        else:
            localEnv.paramvalues[item] = localEnv.savecommand[item]

    localEnv.outputfile = swarmseqfile
    # print(localEnv.outputfile)
    # Pre-modules
    timepremodules = time.time()
    output = cachedOutput

    # Premodules are design for Frama-C stuff so line maps will not be counted
    for localEnv.transforms, m in enumerate(localEnv.premodules):
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initParams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.getoutput()

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())


        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.premodules[cseqenv.transforms - 1].getname() if cseqenv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.premodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.premodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # After-modules
    # remove added parameter
    for item in localEnv.savecommand:
        if item in localEnv.paramvalues:
            del localEnv.paramvalues[item]
    # restore cached parameter
    for item in cachedparams:
        localEnv.paramvalues[item] = cachedparams[item]

    for item in localEnv.loadcommand:
        if item.startswith('env.'):  # which mean the environment gonna be set
            attri = item.replace('env.', '')
            if localEnv.loadcommand[item] == '<get_time>':
                setattr(localEnv, attri, time.time() - timepremodules)
            else:
                setattr(localEnv, attri, cseqenv.loadcommand[item])
        else:
            if localEnv.loadcommand[item] == 'tempfile':
                localEnv.paramvalues[item] = temporaryfile.name

    output = cachedOutput
    # print(output)

    for localEnv.transforms, m in enumerate(localEnv.aftermodules):
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initparams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.output

            if 'inputtooutput' in dir(m):  # linemapping only works on Translator (C-to-C) modules
                localEnv.maps.append(m.outputtoinput)
                localEnv.lastlinenoinlastmodule = m.output.count('\n')

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())

        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.aftermodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    if cseqenv.worker_generate:
        ws = _npw.get_parallel_workspace()
        if not ws or not _path_under_workspace_root(swarmseqfile, ws):
            print("[worker-path-error] func=generate path=%s workspace=%s" % (
                os.path.abspath(swarmseqfile), ws))
            sys.exit(2)
    # output = os.path.abspath(swarmseqfile)
    # with open(listfile, "w") as fout:
    #     fout.write('%s\n' % output)
    with open(listfile, "w") as fout:
        fout.write('%s\n' % swarmseqfile)
    core.utils.saveFile(swarmseqfile, output)


    # Write json log file for counterexample generator
    if dumpEnv:
        ''' Dump cseq environment to json file for counter example
        '''
        dumpObj = {}
        dumpObj['maps'] = localEnv.maps
        dumpObj['backend'] = getInputParamValue(localEnv, 'backend')
        dumpObj['threadnamesmap'] = getInputParamValue(localEnv, 'threadnamesmap')
        dumpObj['threadindexes'] = getInputParamValue(localEnv, 'threadindexes')
        dumpObj['threadindextoname'] = getInputParamValue(localEnv, 'threadindextoname')
        dumpObj['varnamesmap'] = getInputParamValue(localEnv, 'varnamesmap')
        dumpObj['coordstofunctions'] = core.utils.json_serialize(getInputParamValue(localEnv, 'coordstofunctions'))
        dumpObj['outputtofiles'] = localEnv.outputtofiles

        with open(localEnv.outputfile[:-1] + "json", "w") as outfile:
            json.dump(dumpObj, outfile)

    temporaryfile.close()

# add by zy 根据调度字典中的调度顺序生成多个顺序程序
def generateSub(env, config, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile):
    localEnv = copy.deepcopy(env)
    # Restore cache
    try:
        localEnv.aftermodules = copy.deepcopy(env.cachedAftermodules)
        localEnv.maps = copy.deepcopy(env.cachedCseqenvMaps)
        localEnv.outputtofiles = copy.deepcopy(env.cachedCseqenvOutputtofiles)
        localEnv.paramvalues = copy.deepcopy(env.cachedCseqenvParamvalues)

    except copy.error as e:
        raise e

    localEnv.schedulerList = cseqenv.schedulerListDic[i]
    localEnv.intervals = config[c]
    # print(localEnv.intervals)
    # swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, c)
    #Example swarmseqfile: /home/dell/zyworkspace/nichecker/svp_simple/svp_simple_001/_mt_svp_simple_001_001.swarm/_cs__mt_svp_simple_001_001__instance_6.c
    swarmseqfile = seqfile[:-2] + '__instance_%s.c' % (i)
    temporaryfile = NamedTemporaryFile()
    # print swarmseqfile
    # Set environment for pre-module if applicable
    for item in localEnv.savecommand:
        if localEnv.savecommand[item] == 'tempfile':
            localEnv.paramvalues[item] = temporaryfile.name
        else:
            localEnv.paramvalues[item] = localEnv.savecommand[item]
    # print("\033[92mHello! This is generateSub in cseq-subScheduler.py\033[0m")
    localEnv.outputfile = swarmseqfile
    #print("localEnv.outputfile")
    #print(localEnv.outputfile)
    # Pre-modules
    timepremodules = time.time()
    output = cachedOutput

    # Premodules are design for Frama-C stuff so line maps will not be counted
    for localEnv.transforms, m in enumerate(localEnv.premodules):
        # print("In localEnv.premodules")
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initParams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.getoutput()

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())


        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.premodules[cseqenv.transforms - 1].getname() if cseqenv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.premodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.premodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # After-modules
    # remove added parameter
    for item in localEnv.savecommand:
        # print("localEnv.savecommand")
        if item in localEnv.paramvalues:
            del localEnv.paramvalues[item]
    # restore cached parameter
    for item in cachedparams:
        localEnv.paramvalues[item] = cachedparams[item]

    for item in localEnv.loadcommand:
        # print("localEnv.loadcommand")
        if item.startswith('env.'):  # which mean the environment gonna be set
            attri = item.replace('env.', '')
            if localEnv.loadcommand[item] == '<get_time>':
                setattr(localEnv, attri, time.time() - timepremodules)
            else:
                setattr(localEnv, attri, cseqenv.loadcommand[item])
        else:
            if localEnv.loadcommand[item] == 'tempfile':
                localEnv.paramvalues[item] = temporaryfile.name

    output = cachedOutput
    # print(output)

    for localEnv.transforms, m in enumerate(localEnv.aftermodules):
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initparams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.output

            if 'inputtooutput' in dir(m):  # linemapping only works on Translator (C-to-C) modules
                localEnv.maps.append(m.outputtoinput)
                localEnv.lastlinenoinlastmodule = m.output.count('\n')

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())

        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.aftermodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    if cseqenv.worker_generate:
        ws = _npw.get_parallel_workspace()
        if not ws or not _path_under_workspace_root(swarmseqfile, ws):
            print("[worker-path-error] func=generateSub path=%s workspace=%s" % (
                os.path.abspath(swarmseqfile), ws))
            sys.exit(2)
    # output = os.path.abspath(swarmseqfile)
    # with open(listfile, "w") as fout:
    #     fout.write('%s\n' % output)
    with open(listfile, "w") as fout:
        fout.write('%s\n' % swarmseqfile)
    core.utils.saveFile(swarmseqfile, output)
    


    # Write json log file for counterexample generator
    if dumpEnv:
        ''' Dump cseq environment to json file for counter example
        '''
        dumpObj = {}
        dumpObj['maps'] = localEnv.maps
        dumpObj['backend'] = getInputParamValue(localEnv, 'backend')
        dumpObj['threadnamesmap'] = getInputParamValue(localEnv, 'threadnamesmap')
        dumpObj['threadindexes'] = getInputParamValue(localEnv, 'threadindexes')
        dumpObj['threadindextoname'] = getInputParamValue(localEnv, 'threadindextoname')
        dumpObj['varnamesmap'] = getInputParamValue(localEnv, 'varnamesmap')
        dumpObj['coordstofunctions'] = core.utils.json_serialize(getInputParamValue(localEnv, 'coordstofunctions'))
        dumpObj['outputtofiles'] = localEnv.outputtofiles
        # 将localEnv.outputfile中的路径文件存为json文件
        with open(localEnv.outputfile[:-1] + "json", "w") as outfile:
            json.dump(dumpObj, outfile)

    temporaryfile.close()


# add by zy 根据调度字典分割函数生成多个实例
def generateSubFunc(env, schedulingConfig, partitionFuncConfig, c, c2, i, j, seqfile, cachedOutput, cachedparams, dumpEnv, listfile):
    localEnv = copy.deepcopy(env)
    # Restore cache
    try:
        localEnv.aftermodules = copy.deepcopy(env.cachedAftermodules)
        localEnv.maps = copy.deepcopy(env.cachedCseqenvMaps)
        localEnv.outputtofiles = copy.deepcopy(env.cachedCseqenvOutputtofiles)
        localEnv.paramvalues = copy.deepcopy(env.cachedCseqenvParamvalues)

    except copy.error as e:
        raise e

    # localEnv.schedulerList = cseqenv.schedulerListDic[i]
    localEnv.schedulerList = schedulingConfig[c]
    localEnv.intervals = partitionFuncConfig[c2]

    # swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, c)
    #Example swarmseqfile: /home/dell/zyworkspace/nichecker/svp_simple/svp_simple_001/_mt_svp_simple_001_001.swarm/_cs__mt_svp_simple_001_001__instance_6.c
    swarmseqfile = seqfile[:-2] + '__instance_%s_%s_%s.c' % (i, j, c2)
    temporaryfile = NamedTemporaryFile()
    # print swarmseqfile
    # Set environment for pre-module if applicable
    for item in localEnv.savecommand:
        if localEnv.savecommand[item] == 'tempfile':
            localEnv.paramvalues[item] = temporaryfile.name
        else:
            localEnv.paramvalues[item] = localEnv.savecommand[item]
    # print("\033[92mHello! This is generateSubFunc in cseq-subScheduler.py\033[0m")

    localEnv.outputfile = swarmseqfile

    # Pre-modules
    timepremodules = time.time()
    output = cachedOutput

    # Premodules are design for Frama-C stuff so line maps will not be counted
    for localEnv.transforms, m in enumerate(localEnv.premodules):
        # print("In localEnv.premodules")
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initParams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.getoutput()

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())


        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.premodules[cseqenv.transforms - 1].getname() if cseqenv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.premodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.premodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # After-modules
    # remove added parameter
    for item in localEnv.savecommand:
        # print("localEnv.savecommand")
        if item in localEnv.paramvalues:
            del localEnv.paramvalues[item]
    # restore cached parameter
    for item in cachedparams:
        localEnv.paramvalues[item] = cachedparams[item]

    for item in localEnv.loadcommand:
        if item.startswith('env.'):  # which mean the environment gonna be set
            attri = item.replace('env.', '')
            if localEnv.loadcommand[item] == '<get_time>':
                setattr(localEnv, attri, time.time() - timepremodules)
            else:
                setattr(localEnv, attri, cseqenv.loadcommand[item])
        else:
            if localEnv.loadcommand[item] == 'tempfile':
                localEnv.paramvalues[item] = temporaryfile.name

    output = cachedOutput
    

    for localEnv.transforms, m in enumerate(localEnv.aftermodules):
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initparams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.output

            if 'inputtooutput' in dir(m):  # linemapping only works on Translator (C-to-C) modules
                localEnv.maps.append(m.outputtoinput)
                localEnv.lastlinenoinlastmodule = m.output.count('\n')

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())

        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.aftermodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # output = os.path.abspath(swarmseqfile)
    # with open(listfile, "w") as fout:
    #     fout.write('%s\n' % output) 
    with open(listfile, "w") as fout:
        fout.write('%s\n' % swarmseqfile)
    core.utils.saveFile(swarmseqfile, output)      
    
    # Write json log file for counterexample generator
    if dumpEnv:
        ''' Dump cseq environment to json file for counter example
        '''
        dumpObj = {}
        dumpObj['maps'] = localEnv.maps
        dumpObj['backend'] = getInputParamValue(localEnv, 'backend')
        dumpObj['threadnamesmap'] = getInputParamValue(localEnv, 'threadnamesmap')
        dumpObj['threadindexes'] = getInputParamValue(localEnv, 'threadindexes')
        dumpObj['threadindextoname'] = getInputParamValue(localEnv, 'threadindextoname')
        dumpObj['varnamesmap'] = getInputParamValue(localEnv, 'varnamesmap')
        dumpObj['coordstofunctions'] = core.utils.json_serialize(getInputParamValue(localEnv, 'coordstofunctions'))
        dumpObj['outputtofiles'] = localEnv.outputtofiles
        # 将localEnv.outputfile中的路径文件存为json文件
        with open(localEnv.outputfile[:-1] + "json", "w") as outfile:
            json.dump(dumpObj, outfile)

    temporaryfile.close()

def parallelGenerateSubFunc(env, schedulingConfig, c, config_key, interval_config, i, j, seqfile, cachedOutput, cachedparams, dumpEnv, listfile):
    localEnv = copy.deepcopy(env)
    # Restore cache
    try:
        localEnv.aftermodules = copy.deepcopy(env.cachedAftermodules)
        localEnv.maps = copy.deepcopy(env.cachedCseqenvMaps)
        localEnv.outputtofiles = copy.deepcopy(env.cachedCseqenvOutputtofiles)
        localEnv.paramvalues = copy.deepcopy(env.cachedCseqenvParamvalues)

    except copy.error as e:
        raise e

    localEnv.schedulerList = schedulingConfig[c]
    localEnv.intervals = interval_config

    # swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, c)
    #Example swarmseqfile: /home/dell/zyworkspace/nichecker/svp_simple/svp_simple_001/_mt_svp_simple_001_001.swarm/_cs__mt_svp_simple_001_001__instance_6.c
    # swarmseqfile = seqfile[:-2] + '__instance_%s_%s_%s.c' % (i, j, config_key)
    # swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, config_key)
    swarmseqfile = seqfile[:-2] + '__instance_%s.c' % (config_key)
    if cseqenv.worker_generate:
        ws = _npw.get_parallel_workspace()
        if not ws or not str(ws).strip():
            print("[worker-path-error] func=generateSubFunc reason=no_workspace")
            sys.exit(2)
        if not _path_under_workspace_root(swarmseqfile, ws):
            print("[worker-path-error] func=generateSubFunc path=%s workspace=%s" % (
                os.path.abspath(swarmseqfile), os.path.abspath(ws)))
            sys.exit(2)
    temporaryfile = NamedTemporaryFile()
    # print swarmseqfile
    # Set environment for pre-module if applicable
    for item in localEnv.savecommand:
        if localEnv.savecommand[item] == 'tempfile':
            localEnv.paramvalues[item] = temporaryfile.name
        else:
            localEnv.paramvalues[item] = localEnv.savecommand[item]
    print("\033[92mHello! This is parallelGenerateSubFunc in cseq-subScheduler.py\033[0m")
    localEnv.outputfile = swarmseqfile

    # Pre-modules
    timepremodules = time.time()
    output = cachedOutput

    # Premodules are design for Frama-C stuff so line maps will not be counted
    for localEnv.transforms, m in enumerate(localEnv.premodules):
        print("In localEnv.premodules")
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initParams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.getoutput()

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())


        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.premodules[cseqenv.transforms - 1].getname() if cseqenv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.premodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.premodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.premodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # After-modules
    # remove added parameter
    for item in localEnv.savecommand:
        print("localEnv.savecommand")
        if item in localEnv.paramvalues:
            del localEnv.paramvalues[item]
    # restore cached parameter
    for item in cachedparams:
        localEnv.paramvalues[item] = cachedparams[item]

    for item in localEnv.loadcommand:
        if item.startswith('env.'):  # which mean the environment gonna be set
            attri = item.replace('env.', '')
            if localEnv.loadcommand[item] == '<get_time>':
                setattr(localEnv, attri, time.time() - timepremodules)
            else:
                setattr(localEnv, attri, cseqenv.loadcommand[item])
        else:
            if localEnv.loadcommand[item] == 'tempfile':
                localEnv.paramvalues[item] = temporaryfile.name

    output = cachedOutput
    

    for localEnv.transforms, m in enumerate(localEnv.aftermodules):
        try:
            timeBefore = time.time()
            if localEnv.debug:
                print "/* " + m.getname(),

            # print m.getname()
            m.initparams(localEnv)
            m.loadfromstring(output, localEnv)
            output = m.output

            if 'inputtooutput' in dir(m):  # linemapping only works on Translator (C-to-C) modules
                localEnv.maps.append(m.outputtoinput)
                localEnv.lastlinenoinlastmodule = m.output.count('\n')

            if localEnv.debug:
                fileno = str(localEnv.transforms + 1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (localEnv.debugpath, fileno, m.getname()), m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                        m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if localEnv.debug and 'markedoutput' in dir(m):  # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (localEnv.debugpath, fileno, m.getname()), m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (localEnv.debugpath, fileno, m.getname()),
                                    m.getlinenumbertable())

        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (
            str(e), localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            print "%s%s%s" % (
            core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True),
            core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (localEnv.aftermodules[localEnv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (
            localEnv.aftermodules[localEnv.transforms - 1].getname() if localEnv.transforms > 0 else '',
            localEnv.aftermodules[localEnv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    abs_swarmseqfile = os.path.abspath(swarmseqfile)
    with open(listfile, "w") as fout:
        fout.write('%s\n' % abs_swarmseqfile)
    core.utils.saveFile(abs_swarmseqfile, output)
    


    # Write json log file for counterexample generator
    if dumpEnv:
        ''' Dump cseq environment to json file for counter example
        '''
        dumpObj = {}
        dumpObj['maps'] = localEnv.maps
        dumpObj['backend'] = getInputParamValue(localEnv, 'backend')
        dumpObj['threadnamesmap'] = getInputParamValue(localEnv, 'threadnamesmap')
        dumpObj['threadindexes'] = getInputParamValue(localEnv, 'threadindexes')
        dumpObj['threadindextoname'] = getInputParamValue(localEnv, 'threadindextoname')
        dumpObj['varnamesmap'] = getInputParamValue(localEnv, 'varnamesmap')
        dumpObj['coordstofunctions'] = core.utils.json_serialize(getInputParamValue(localEnv, 'coordstofunctions'))
        dumpObj['outputtofiles'] = localEnv.outputtofiles
        # 将localEnv.outputfile中的路径文件存为json文件
        with open(localEnv.outputfile[:-1] + "json", "w") as outfile:
            json.dump(dumpObj, outfile)

    temporaryfile.close()




def main():
    '''                   '''
    ''' I. Initialisation '''
    '''                   '''
    cseqenv.cmdline = sys.argv
    cseqenv.starttime = time.time()    # save wall time

    # set option
    import pickle
    with open(_data_file('absOption'), 'rb') as flagfile:
        absOption = pickle.load(flagfile)
    # print(absOption['loopAbs'])
    cseqenv.loopAbs = absOption['loopAbs']
    cseqenv.proSlice = absOption['proSlice']
    cseqenv.labelReduc = absOption['labelReduc']
    cseqenv.SchedulingSR = absOption['SchedulingSR']
    cseqenv.tileFilter = absOption.get('tileFilter', False)
    cseqenv.tileFilterMode = absOption.get('tileFilterMode', 'afs')
    if cseqenv.tileFilterMode not in ('afs', 'bfs'):
        print("error: tileFilterMode must be afs or bfs")
        sys.exit(2)
    # print("use loopAbs:%s use slice:%s use labelReduc:%s" % (cseqenv.loopAbs, cseqenv.proSlice, cseqenv.labelReduc))

    # Extract the configuration from the command-line or set it to the default.
    cseqenv.chainname = core.utils.extractparamvalue(cseqenv.cmdline, '-l','--load', core.config.defaultswarmchain)
    cseqenv.chainfile = os.path.join(
        CSEQ_ROOT, 'modules', '%s.chain' % core.utils.extractparamvalue(cseqenv.cmdline, '-l', '--load', core.config.defaultswarmchain)
    )

    if not core.utils.fileExists(cseqenv.chainfile):
        # print cseqenv.chainfile
        usage(cseqenv.cmdline[0], 'error: unable to open chain file (%s)' % cseqenv.chainfile, showhelp=False)
    else:
        # print "chain file: " + cseqenv.chainfile
        pass

    swarmmod = False
    suffix = ''
    loadtype = 0   # normal
    dumpEnv = False

    # Import all modules in the current configuration.
    for modulename in core.utils.printFile(cseqenv.chainfile).splitlines():
        if not modulename.startswith('#') and len(modulename) >= 1:
            modulename = modulename.strip()
            loadtype = 0

            if modulename == "@swarm":
                swarmmod = True
                continue

            if modulename.startswith("@save"):
                cseqenv.savecommand = parseChainCommand(modulename.replace("@save", "").strip())
                continue

            if modulename.startswith("@load"):
                cseqenv.loadcommand = parseChainCommand(modulename.replace("@load", "").strip())
                continue

            if modulename.startswith("@pre"):
                modulename = modulename.replace("@pre", "").strip()
                loadtype = 1 # pre

            if modulename.startswith("@after"):
                modulename = modulename.replace("@after", "").strip()
                loadtype = 2 # after

            try:
                mod = importlib.import_module('modules.'+modulename)
                if loadtype == 0:
                    cseqenv.modules.append(getattr(mod, modulename)())
                elif loadtype == 1:
                    cseqenv.premodules.append(getattr(mod, modulename)())
                else:
                    cseqenv.aftermodules.append(getattr(mod, modulename)())
                    # print(cseqenv.aftermodules)
            except ImportError as e:
                print "Unable to import module '%s',\nplease check installation.\n" % modulename
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)
            except AttributeError as e:
                print "Unable to load module '%s',\nplease check that the module filename,\nthe entry in the chain-file, and\nthe top-level classname in the module correctly match.\n" % modulename
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)
            except Exception as e:
                print "Unable to initialise module '%s':\n%s.\n" % (modulename, str(e))
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)

    # Init modules.
    for m in cseqenv.modules:
        try:
            if 'init' in dir(m):
                m.init()
        except Exception as e:
            print "Unable to initialise module '%s':\n%s.\n" % (m.getname(), str(e))
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # Init pre modules.
    for m in cseqenv.premodules:
        try:
            if 'init' in dir(m):
                m.init()
        except Exception as e:
            print "Unable to initialise module '%s':\n%s.\n" % (m.getname(), str(e))
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # Init after modules.
    for m in cseqenv.aftermodules:
        try:
            if 'init' in dir(m):
                m.init()
        except Exception as e:
            print "Unable to initialise module '%s':\n%s.\n" % (m.getname(), str(e))
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    # Init module parameters.
    #
    # Modules can have input and output parameters.
    # Any module input that is not the output of a previous module
    # is a front-end parameter
    # (it is displayed in the usage() screen, and
    #  it can be provided to the front-end in the command-line)
    inParams = []      # module-specific input parameters seen so far
    inParamIDs = []
    inparamvalues = {}

    outParams = []     # module-specific output parameters seen so far
    outParamIDs = []
    outparamvalues = {}

    for m in cseqenv.modules + cseqenv.aftermodules:
        try:
            for p in m.inputparamdefs:  # global input params seen so far
                if p.id not in inParamIDs:
                    inParamIDs.append(p.id)
                    inParams.append(p)

                # if the input param  p  is new and
                # no previous module generates it
                # (i.e., it is not an output param for any previous module)
                # then it needs to be a global (front-end) input
                if p.id not in outParamIDs:
                    cseqenv.paramIDs.append(p.id)
                    cseqenv.params.append(p)

            for p in m.outputparamdefs:  # output params seen so far
                if p.id not in outParamIDs:
                    outParamIDs.append(p.id)
                    outParams.append(p)

        except Exception as e:
            print "Unable to initialise module '%s':\n%s.\n" % (m.getname(), str(e))
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)

    '''                '''
    ''' II. Parameters '''
    '''                '''
    # Parse command-line.
    try:
        shortargs = "hHdi:o:I:e:DSMvl:LC:YZ:c:"
        longargs = [ "help", "detailedhelp", "detail", "input=", "output=", "include=",
                     "error-label=",
                     "debug", "symbols", "modules", "version",
                     "load=", "list-chains",
                     "config-swarm-context-bounded=", "contextswitch", "list-instance=", "suffix=", "dump-env",
                     "contexts=", "cores=",  
                     "config-swarm-func-partitioning=",
                     "bootstrap-only", "worker-generate", "part-config=",
                     ]    # <-- append module params here

        # add one command-line parameter for each module-specific parameter
        for p in cseqenv.params:
            longargs.append("%s%s" % (p.id, '' if p.isflag() else '='))
        # print(longargs)

        cseqenv.opts, cseqenv.args = getopt.getopt(sys.argv[1:], shortargs, longargs)

    except getopt.GetoptError, err:
        usage(cseqenv.cmdline[0], 'error: ' +str(err))

    for o, a in cseqenv.opts:
        if   o in ("-v", "--version")       : 
            print FRAMEWORK_VERSION; return
        elif o in ("-h", "--help")          : usage(cseqenv.cmdline[0],'')
        elif o in ("-H", "--detailedhelp")  : usage(cseqenv.cmdline[0],'',detail=True)
        elif o in ("-l", "--load")          : pass # handled beforehand, see above
        elif o in ("-L", "--list-modules")  : 
            print (listmodulechains())
            sys.exit(0)
        elif o in ("-D", "--debug")         : cseqenv.debug = True
        elif o in ("-S", "--showsymbols")   : cseqenv.showsymbols = True
        elif o in ("-d", "--detail")        : detail = True
        elif o in ("-i", "--input")         : cseqenv.inputfile = a
        elif o in ("-o", "--output")        : cseqenv.outputfile = a
        elif o in ("-I", "--include")       : cseqenv.includepath = a
        elif o in ("-C", "--config-swarm-context-bounded")  : cseqenv.schedulingConfigFile = a
        elif o in ("-c", "--config-swarm-func-partitioning")  : cseqenv.partitionFuncConfigFile = a
        elif o in ("-Y", "--contextswitch") : cseqenv.contextswitch = True
        elif o in ("-Z", "--list-instance") : cseqenv.listfile = a
        elif o in ("--suffix", ) : suffix = a
        elif o in ("--dump-env", ) : dumpEnv = True
        elif o in ("--contexts",): cseqenv.contexts = int(a)
        elif o in ("--cores",): cseqenv.cores= int(a)
        elif o in ("--bootstrap-only",): cseqenv.bootstrap_only = True
        elif o in ("--worker-generate",): cseqenv.worker_generate = True
        elif o in ("--part-config",): cseqenv.partConfigFile = a
        else: # module-specific parameters
            cseqenv.paramvalues[o[2:]] = a

    if cseqenv.bootstrap_only and cseqenv.worker_generate:
        print("error: --bootstrap-only and --worker-generate cannot be used together")
        sys.exit(2)

    # Basic parameter check.
    if not cseqenv.inputfile: usage(cseqenv.cmdline[0], 'error: input file name not specified.')
    if not core.utils.fileExists(cseqenv.inputfile): usage(cseqenv.cmdline[0], 'error: unable to open input file (%s)' % cseqenv.inputfile, showhelp=False)
    if not core.utils.fileExists(cseqenv.chainfile): usage(cseqenv.cmdline[0], 'error: unable to open module-chain file (%s)' % cseqenv.chainfile, showhelp=False)

    # 优化前需要进行json检查  流程优化后 调用时还没有json
    # if cseqenv.configFile != '' and not os.path.isfile(cseqenv.configFile):
    #     usage(cseqenv.cmdline[0], 'error: unable to open configuration file (%s)' % cseqenv.configFile, showhelp=False)

    # All global parameters (calculated above) should be in the command-line.
    for p in cseqenv.params:
        if not p.optional and not p.default:
            usage(cseqenv.cmdline[0], 'error: %s (option --%s) not specified.' % (p.description, p.id))

    # Debug setup.
    cseqenv.debugpath = core.config.debugpath
    if not os.path.exists(core.config.debugpath):
        os.makedirs(core.config.debugpath)
    elif cseqenv.debug:
        shutil.rmtree(core.config.debugpath)
        os.makedirs(core.config.debugpath)

    '''              '''
    ''' III. Merging '''
    '''              '''
    # Load the input file.
    input = core.utils.printFileRows(cseqenv.inputfile)

    # Patch for SVCOMP2016 .i file
    if cseqenv.inputfile.endswith(".i") and core.utils.isPreprocessed(cseqenv.inputfile):
        input = core.utils.stripIfNeeded(cseqenv.inputfile)[1]
        cseqenv.inputfile = cseqenv.inputfile[:-2] + '.c'
        core.utils.saveFile(cseqenv.inputfile, input)
    # print('Input file: %s' % cseqenv.inputfile)
    dirname, filename = os.path.split(os.path.abspath(cseqenv.inputfile))
    if cseqenv.worker_generate:
        ws = _npw.get_parallel_workspace()
        if not ws or not str(ws).strip():
            print("error: --worker-generate requires non-empty NICHECKER_PARALLEL_WORKSPACE")
            sys.exit(2)
        swarmdirname = os.path.abspath(ws).replace('\\', '/') + '/'
        if not swarmdirname.endswith('/'):
            swarmdirname += '/'
        if not os.path.exists(swarmdirname):
            os.makedirs(swarmdirname)
    elif _npw.get_parallel_workspace():
        swarmdirname = os.path.abspath(_npw.get_parallel_workspace()).replace('\\', '/') + '/'
        if not swarmdirname.endswith('/'):
            swarmdirname += '/'
        if not os.path.exists(swarmdirname):
            os.makedirs(swarmdirname)
    else:
        swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % suffix
        if not os.path.exists(swarmdirname):
            os.makedirs(swarmdirname)
    seqfile = swarmdirname + '_cs_' + filename

    # Output file
    if cseqenv.listfile == '':
        cseqenv.listfile = swarmdirname + 'swarm_instances.list'

    # Merge all the source files into a single string.
    try:
        cseqenv.moduleID = 'merger'

        Merger = core.merger.Merger()
        Merger.loadfromstring(input,cseqenv)
        output = Merger.output
        cseqenv.transforms += 1


        if cseqenv.debug:
            core.utils.saveFile('%s/_00_input___merger.c' % core.config.debugpath, input)
            core.utils.saveFile('%s/_00_marked__merger.c' % cseqenv.debugpath,Merger.markedoutput)
            core.utils.saveFile('%s/_00_output__merger.c' % core.config.debugpath,output)
            core.utils.saveFile('%s/_00_linemap__merger.c' % core.config.debugpath,Merger.getlinenumbertable())

    except ParseError as e:
        print "Parse error (%s):\n" % str(e)
        print "%s%s%s" % (core.utils.colors.HIGHLIGHT, core.utils.snippet(output,Merger.getLineNo(e),Merger.getColumnNo(e),5,True), core.utils.colors.NO)
        sys.exit(1)
    except exceptions.SystemExit as e: # the module invoked sys.exit()
        sys.exit(1)
    except:
        traceback.print_exc(file=sys.stdout)
        sys.exit(1)

    #
    if cseqenv.showsymbols:
        Parser = core.parser.Parser()
        Parser.loadfromstring(output)
        Parser.ast.show()
        sys.exit(0)

    '''                    '''
    ''' IV. Transformation '''
    '''                    '''
    cseqenv.maps.append(Merger.outputtoinput)
    cseqenv.outputtofiles = Merger.outputtofiles

    # 获取文件的绝对路径
    inputfile_path = os.path.abspath(cseqenv.inputfile)

    # 提取目录名和文件名
    dirname, filename = os.path.split(inputfile_path)
    config_json_path = os.path.join(dirname, 'schedulingSeqConfig.json')
    if _npw.get_parallel_workspace() and cseqenv.schedulingConfigFile:
        config_json_path = cseqenv.schedulingConfigFile
    output_file_path = _workspace_or_input_file(dirname, 'reducedConfig.json')
    output_runtime_path = _workspace_or_input_file(dirname, 'SSR_Runtime.json')

    # 创建 `tileSelectionConfig` 文件夹路径（并行生成时每任务独立 workspace 下）
    tile_selection_config_dir = _npw.tile_selection_dir(os.path.join(dirname, "tileSelectionConfig"))

    import pickle
    modedict = {}
    with open(_data_file('modefile'), 'rb') as modefile:
        modedict = pickle.load(modefile)
    isrdict = {}
    with open(_data_file('dictfile'), 'rb') as dictfile:
        isrdict = pickle.load(dictfile)

    # 获取 var 键的值
    keyvalue = modedict['globalVariable']
    keymode = modedict['mode']

    # 在 `tileSelectionConfig` 文件夹中创建保存 `newFPConfig` 的路径
    # outputFPConfig = os.path.join(tile_selection_config_dir, "{}_{}_{}_newFPConfig.json".format(filename[:-2], keyvalue, keymode))
    outputFPConfig = os.path.join(tile_selection_config_dir, "newFPConfig.json")
    # # 在 `tileSelectionConfig` 文件夹中创建保存 `totalFPConfig` 的路径, nofilter
    # outputFPConfig = os.path.join(tile_selection_config_dir, "{}_{}_{}_totalFPConfig.json".format(filename[:-2], keyvalue, keymode))



    # 检查并删除已存在的配置文件（并行子进程不删除源目录下的共享文件，避免任务间互相删除）
    if not _npw.get_parallel_workspace():
        if os.path.exists(config_json_path):
            os.remove(config_json_path)
        if os.path.exists(output_file_path):
            os.remove(output_file_path)



    # Run all modules in a sequence
    # print("run modules")
    insertLabelOutput = ''
    for cseqenv.transforms, m in enumerate(cseqenv.modules):
        

        # print m.name()
        try:
            timeBefore = time.time()
            if cseqenv.debug:
                print "/* " + m.getname(),

            if m.getname() == "lazyseq_parallel": 
                if cseqenv.schedulingConfigFile != '' or cseqenv.partitionFuncConfigFile != '':
                    cseqenv.contextswitch = True

            m.initparams(cseqenv)
            m.loadfromstring(output, cseqenv)
            output = m.output



            if m.name() in ['inliner', 'slice', 'LoopAbstraction', 'insertLabel', 'SequenceReduction']:
                # print(output)
                pass

            if m.name() in ['slice'] and cseqenv.proSlice:
                fileName = _ws_filepathprefix(cseqenv.inputfile, 'istLab_')
                core.utils.saveFile(fileName, output)

                # data.json
                import pickle
                modedict = {}
                with open(_data_file('modefile'), 'rb') as modefile:
                    modedict = pickle.load(modefile)
                isrdict = {}
                with open(_data_file('dictfile'), 'rb') as dictfile:
                    isrdict = pickle.load(dictfile)

                data = {
                    "var": modedict['globalVariable'],
                    "age": 30,
                    "mode": modedict['mode']
                }

                for func in m.funcdict:
                    isr = func  # func[:func.rfind('_')]
                    if isr in isrdict:
                        data[func] = isrdict[isr].getPrio()
                data['main_task'] = 0  # 'main_task_0'

                with open(_npw.artifact_path('data.json'), 'w') as f:
                    json.dump(data, f)

                # call jar
                cmd2 = ["java", "-jar", _jar_file("testSlice.jar"), fileName]
                # print(cmd2)
                try:
                    output2 = subprocess.check_output(cmd2, stderr=subprocess.STDOUT)
                # print(output2)
                except subprocess.CalledProcessError as e:
                    print("java program err %s", e.output)
                    exit()

                output = m.codeWithoutFuncdef
                labelFile = _ws_filepathprefix(cseqenv.inputfile, 'slice_seq_istLab_')
                src = open(labelFile, "r")
                lines = (src.read()).split('\n')
                q = 0
                while q < len(lines):
                    output += lines[q]
                    output += '\n'
                    q += 1
                src.close()


                pass

            if m.name() in ['insertLabel']:
               if not cseqenv.labelReduc:
                   insertLabelOutput = output

               else:
                    fileName = _ws_filepathprefix(cseqenv.inputfile, 'istLab_')
                    core.utils.saveFile(fileName, output)

                    import pickle
                    modedict = {}
                    with open(_data_file('modefile'), 'rb') as modefile:
                        modedict = pickle.load(modefile)
                    isrdict = {}
                    with open(_data_file('dictfile'), 'rb') as dictfile:
                        isrdict = pickle.load(dictfile)

                    data = {
                        "var": modedict['globalVariable'],
                        "age": 30,
                        "mode": modedict['mode']
                    }
                    for func in m.funcdict:
                        isr = func[:func.rfind('_')]
                        if isr in isrdict:
                            data[func] = isrdict[isr].getPrio()
                    data['main_task_0'] = 0


                    with open(_npw.artifact_path('data.json'), 'w') as f:
                        json.dump(data, f)
                    print('data.json: %s'%data)

                    cmd2 = ["java", "-jar", _jar_file("testLabelReduc.jar"), fileName]
                    # print(cmd2)
                    try:
                        output2 = subprocess.check_output(cmd2, stderr=subprocess.STDOUT)
                    # print(output2)
                    except subprocess.CalledProcessError as e:
                        print("java program err %s", e)
                        exit()

                    output = m.codeWithoutFuncdef
                    labelFile = _ws_filepathprefix(cseqenv.inputfile, 'label_istLab_')
                    src = open(labelFile, "r")
                    lines = (src.read()).split('\n')
                    q = 0
                    while q < len(lines):
                        output += lines[q]
                        output += '\n'
                        q += 1
                    src.close()
                    insertLabelOutput = output
                    pass
               
            # Generate config file : schedulingConfigFile + partitionFuncConfigFile
            if m.getname() == "lazyseq_parallel":
                print("\033[34mGenerate config file: schedulingConfigFile + partitionFuncConfigFile\033[0m")

                # 读取lazyseq_parallel中生成的字典v_access_records到全局字典global_v_access_records中，v_access_records存储每个函数中关于待检测全局变量的第一和最后一个访问位置
                cseqenv.global_v_access_records = m.v_access_records.copy() 
                
                cseqenv.contextswitch = False
                if cseqenv.worker_generate:
                    # Worker must consume upstream-assigned reduced/part configs as read-only inputs.
                    print("[worker-config-guard] skip config regeneration in worker mode")
                else:
                    if cseqenv.schedulingConfigFile != '':
                        # generate SchedulerNameDic
                        schedulingConfigGen = bin.genSchedulerDic.genSchedulerDic()
                        schedulingConfigGen.generateSchedulerNameDic(cseqenv.schedulingConfigFile, cseqenv.contexts, m.threadNameList)
                        cseqenv.schedulerListDic = schedulingConfigGen.schedulerNameDic
                        print("cseqenv.schedulerListDic")
                        print(cseqenv.schedulerListDic)
                        cseqenv.metric_tsche = len(cseqenv.schedulerListDic)
                        _log_ssr_metric(cseqenv, 'schedule_generated', tsche=cseqenv.metric_tsche)

                        # isCaptureThreadName is True if a configuration file with context-bounded is generated
                        cseqenv.isCaptureThreadName = True
                    
                    if cseqenv.partitionFuncConfigFile != '':
                        verismartEnv = {}
                        with open(os.path.join(CSEQ_ROOT, "swarmEnv.json"), 'r') as f:
                            verismartEnv = json.load(f)


                        partitionFuncConfigGen = bin.utils.ConfigGenerator(m.threadLinesStr, verismartEnv['window-length'], verismartEnv['picked-window'],
                                                          verismartEnv['instances-limit'], consecutive=(not verismartEnv['scatter']),
                                                          double=verismartEnv['shifted-window'], skiplist=verismartEnv['skip-thread'])
                        partitionFuncConfigGen.generatingConfig(cseqenv.partitionFuncConfigFile, softLimit=verismartEnv['soft-limit'], hardLimit=verismartEnv['hard-limit'],
                                               randomness=(not verismartEnv['no-random']), start=verismartEnv['start-sample']) 



                output = insertLabelOutput
                # print(output)
                pass

            if m.name() in ['SequenceReduction'] and cseqenv.SchedulingSR and not cseqenv.worker_generate:
                fileName = _ws_filepathprefix(cseqenv.inputfile, 'SSR_')
                core.utils.saveFile(fileName, output)


                # data.json
                import pickle
                modedict = {}
                with open(_data_file('modefile'), 'rb') as modefile:
                    modedict = pickle.load(modefile)
                isrdict = {}
                with open(_data_file('dictfile'), 'rb') as dictfile:
                    isrdict = pickle.load(dictfile)
                
                data = {
                    "var": modedict['globalVariable'],
                    "age": 30,
                    "mode": modedict['mode']
                }
                
                for func in m.funcdict:
                    isr = func.rsplit('_', 1)[0]  # 去掉最后一个 '_0'
                    if isr in isrdict:
                        data[func] = isrdict[isr].getPrio()
                data['main_task_0'] = 0 

                with open(_npw.artifact_path('data.json'), 'w') as f:
                    json.dump(data, f)
 
                # 构建命令
                command = [
                    'java', '-jar', _jar_file('testPatternAnalysis.jar'),
                    fileName,
                    _npw.artifact_path('data.json'),
                    config_json_path
                ]
                
                try:
                    output3 = subprocess.check_output(command, stderr=subprocess.STDOUT)
                    # 将output3解码为字符串
                    output3_str = output3.decode('utf-8')

                    #testPatternAnalysis.jar的输出格式为：{字典内容} {运行时间} ms
                    # 使用正则表达式分离字典内容和运行时间
                    match = re.search(r'(\{.*\})\s+(\d+)\s+ms', output3_str)
                    if match:
                            dictionary_str = match.group(1)
                            runtime_str = match.group(2)

                            # 将字典字符串转换为JSON兼容格式
                            json_compatible_str = re.sub(r'(\d+)=', r'"\1": ', dictionary_str)
                            try:
                                data = json.loads(json_compatible_str)
                                # 将JSON对象写入文件
                                with open(output_file_path, 'w') as output_file:
                                    json.dump(data, output_file)
                            except ValueError as e:
                                print("Failed to decode JSON:", e)

                            # 将运行时间写入另一个文件
                            try:
                                with open(output_runtime_path, 'w') as runtime_file:
                                    runtime_file.write(runtime_str + " ms")
                            except IOError as e:
                                print("Error writing runtime to file {}: {}".format(output_runtime_path, e))
                    else:
                        print("Output format not recognized")

                except subprocess.CalledProcessError as e:
                    print("Java program error:", e)
                    exit()

                # 读取 JSON 文件到字典
                try:
                    with open(output_file_path, 'r') as json_file:
                        temp_dict = json.load(json_file)
                        # 转换键为整数
                        cseqenv.reducedSchedulingDic = {int(key): value for key, value in temp_dict.items()}
                except IOError as e:
                    print("Error reading file {}: {}".format(output_file_path, e))
                except ValueError as e:
                    print("Error parsing JSON from file {}: {}".format(output_file_path, e))

                cseqenv.schedulingConfigFile = output_file_path
                cseqenv.schedulerListDic = cseqenv.reducedSchedulingDic
                cseqenv.metric_rsche = len(cseqenv.reducedSchedulingDic)
                _log_ssr_metric(
                    cseqenv,
                    'schedule_reduced',
                    tsche=getattr(cseqenv, 'metric_tsche', 'NA'),
                    rsche=cseqenv.metric_rsche
                )
                              
                pass
            

            # linemapping only works on Translator (C-to-C) modules
            if 'inputtooutput' in dir(m) and m.getname() and m.getname() != 'lazyseq_parallel':
                cseqenv.maps.append(m.outputtoinput)
                cseqenv.lastlinenoinlastmodule = m.output.count('\n')

            if cseqenv.debug:
                fileno = str(cseqenv.transforms+1).zfill(2)
                core.utils.saveFile('%s/_%s_input___%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.input)
                core.utils.saveFile('%s/_%s_output__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.output)
                try:
                    # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                    core.utils.saveFile('%s/_%s_symbols__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.Parser.printsymbols())
                except AttributeError:
                    pass
                print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

            if cseqenv.debug and 'markedoutput' in dir(m): # current module is a Translator
                core.utils.saveFile('%s/_%s_marked__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.markedoutput)
                core.utils.saveFile('%s/_%s_linemap__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.getlinenumbertable())

        except ParseError as e:
            print "Parse error (%s) while performing %s->%s:\n" % (str(e), cseqenv.modules[cseqenv.transforms-1].getname() if cseqenv.transforms>0 else '', cseqenv.modules[cseqenv.transforms].getname())
            print "%s%s%s" % (core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True), core.utils.colors.NO)
            sys.exit(1)
        except core.module.ModuleParamError as e:
            print "Module error (%s).\n" % (str(e))
            sys.exit(1)
        except core.module.ModuleError as e:
            print "Error from %s module: %s.\n" % (cseqenv.modules[cseqenv.transforms].getname(), str(e)[1:-1])
            sys.exit(1)
        except KeyboardInterrupt as e:
            sys.exit(1)
        except ImportError as e:
            print "Import error (%s),\nplease re-install the tool.\n" % str(e)
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
        except Exception as e:
            print "Error while performing %s->%s:\n" % (cseqenv.modules[cseqenv.transforms-1].getname() if cseqenv.transforms>0 else '', cseqenv.modules[cseqenv.transforms].getname())
            traceback.print_exc(file=sys.stdout)
            sys.exit(1)
    

    # Swarm Generator
    if cseqenv.contextswitch:
        # Run all modules in a sequence
        for cseqenv.transforms, m in enumerate(cseqenv.aftermodules):
            try:
                timeBefore = time.time()
                if cseqenv.debug:
                    print "/* " + m.getname(),

                m.initparams(cseqenv)
                m.loadfromstring(output, cseqenv)
                output = m.output


                if cseqenv.debug:
                    fileno = str(cseqenv.transforms+1).zfill(2)
                    core.utils.saveFile('%s/_%s_input___%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.input)
                    core.utils.saveFile('%s/_%s_output__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.output)
                    try:
                        # core.utils.saveFile('%s/_%s_ast__%s.c' % (cseqenv.debugpath,fileno,m.getname()), str(m.Parser.ast.show()))
                        core.utils.saveFile('%s/_%s_symbols__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.Parser.printsymbols())
                    except AttributeError:
                        pass
                    print "[%s] ok %0.2fs */" % (fileno, int(time.time()) - int(timeBefore))

                if cseqenv.debug and 'markedoutput' in dir(m): # current module is a Translator
                    core.utils.saveFile('%s/_%s_marked__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.markedoutput)
                    core.utils.saveFile('%s/_%s_linemap__%s.c' % (cseqenv.debugpath,fileno,m.getname()),m.getlinenumbertable())

                print("Swarm Generator")

            except ParseError as e:
                print "Parse error (%s) while performing %s->%s:\n" % (str(e), cseqenv.aftermodules[cseqenv.transforms-1].getname() if cseqenv.transforms>0 else '', cseqenv.aftermodules[cseqenv.transforms].getname())
                print "%s%s%s" % (core.utils.colors.HIGHLIGHT, core.utils.snippet(output, m.getLineNo(e), m.getColumnNo(e), 5, True), core.utils.colors.NO)
                sys.exit(1)
            except core.module.ModuleParamError as e:
                print "Module error (%s).\n" % (str(e))
                sys.exit(1)
            except core.module.ModuleError as e:
                print "Error from %s module: %s.\n" % (cseqenv.aftermodules[cseqenv.transforms].getname(), str(e)[1:-1])
                sys.exit(1)
            except KeyboardInterrupt as e:
                sys.exit(1)
            except ImportError as e:
                print "Import error (%s),\nplease re-install the tool.\n" % str(e)
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)
            except Exception as e:
                print "Error while performing %s->%s:\n" % (cseqenv.aftermodules[cseqenv.transforms-1].getname() if cseqenv.transforms>0 else '', cseqenv.aftermodules[cseqenv.transforms].getname())
                traceback.print_exc(file=sys.stdout)
                sys.exit(1)

    else:
        schedulingConfig = {}
        partitionFuncConfig = {}
        partConfig = {}
        if cseqenv.schedulingConfigFile != '':
            schedulingConfig = core.utils.parseConfig(cseqenv.schedulingConfigFile)
        if cseqenv.partitionFuncConfigFile != '':
            partitionFuncConfig = core.utils.parseConfig(cseqenv.partitionFuncConfigFile)
            # print(partitionFuncConfig)
        if cseqenv.partConfigFile != '':
            partConfig = core.utils.parseConfig(cseqenv.partConfigFile)

        
        # save source code for multiple generation
        cachedOutput = output
        # save environment if there is save and log
        cachedparams = {}
        for item in cseqenv.savecommand:
            if item == 'backend' and item not in cseqenv.paramvalues:
                cseqenv.paramvalues[item] = 'cbmc'
            if item == 'rounds' and item in cseqenv.paramvalues and int(cseqenv.paramvalues[item]) > 1:
                cseqenv.savecommand[item] = cseqenv.paramvalues[item]
            if item in cseqenv.paramvalues:
                cachedparams[item] = cseqenv.paramvalues[item]

        try:
            # Cache object and modules
            cseqenv.cachedAftermodules = copy.deepcopy(cseqenv.aftermodules)
            cseqenv.cachedCseqenvMaps = copy.deepcopy(cseqenv.maps)
            cseqenv.cachedCseqenvOutputtofiles = copy.deepcopy(cseqenv.outputtofiles)
            cseqenv.cachedCseqenvParamvalues = copy.deepcopy(cseqenv.paramvalues)
        except copy.error as e:
            raise e

        # Instance generation: translator_handler runs outer parallel workers; no inner multiprocessing.Pool.
        starttime = time.time()
        seqFileList = []
        tasks = []
        gen_mode = None
        # 定义一个字典，用于存储所有的 `newFPConfig`
        all_newFPConfigs = {}
        print("Generating sequential programs...")      
        if cseqenv.schedulingConfigFile != '':
            if len(schedulingConfig) == 0:
                print("No atomicity violations were detected under the current context configuration")
                sys.exit(0)
        # Context-bounded + Partition function (or worker part-config generation)
        if cseqenv.schedulingConfigFile != '' and (cseqenv.partitionFuncConfigFile != '' or cseqenv.partConfigFile != ''):
            gen_mode = 'subfunc'

            if cseqenv.worker_generate and cseqenv.partConfigFile != '':
                gen_mode = 'subfunc_worker_part'
                if len(partConfig) == 0:
                    print("No part-config entries for worker generation")
                    sys.exit(2)
                for i, config_key in enumerate(partConfig):
                    sched_key = _resolve_sched_key_from_part_key(str(config_key), schedulingConfig)
                    if sched_key is None:
                        print("[worker-part-config][WARN] skip config_key=%s: no matching scheduling key" % str(config_key))
                        continue
                    listfile = cseqenv.listfile + '.part%s' % i
                    seqFileList.append(listfile)
                    task_args = (
                        cseqenv,
                        schedulingConfig,
                        sched_key,
                        str(config_key),
                        partConfig[config_key],
                        i,
                        0,
                        seqfile,
                        cachedOutput,
                        cachedparams,
                        dumpEnv,
                        listfile
                    )
                    tasks.append(task_args)
            elif cseqenv.bootstrap_only:
                for i, c in enumerate(schedulingConfig):
                    newFPConfig = _generate_fp_config(partitionFuncConfig, schedulingConfig, c)

                    # 将 newFPConfig 的第二层 key 直接提升为顶层 key
                    for second_key, third_dict in newFPConfig.items():
                        new_key = "%s_%s" % (second_key, i)    # 用第一层索引 i 作为后缀，避免重复
                        all_newFPConfigs[new_key] = third_dict

                    for j, c2 in enumerate(newFPConfig):
                        listfile = cseqenv.listfile + '.part%s_%s' % (i, j)
                        seqFileList.append(listfile)
                        task_args = (
                            cseqenv,
                            schedulingConfig,
                            c,
                            c2,
                            new_key,
                            i,
                            j,
                            seqfile,
                            cachedOutput,
                            cachedparams,
                            dumpEnv,
                            listfile
                        )
                        tasks.append(task_args)

                try:
                    with open(outputFPConfig, 'w') as json_file:
                        json.dump(all_newFPConfigs, json_file, separators=(',', ':'), indent=4)
                    print("All newFPConfigs successfully saved to %s" % outputFPConfig)
                except IOError as e:
                    print("Failed to save newFPConfigs to %s: %s" % (outputFPConfig, e))
                sys.exit(0)
            else:
                tile_total_before = 0
                tile_total_after = 0
                for i, c in enumerate(schedulingConfig):
                    newFPConfig = _generate_fp_config(partitionFuncConfig, schedulingConfig, c)
                    all_newFPConfigs[i] = newFPConfig
                    metric = getattr(cseqenv, 'last_tile_metric', None)
                    if isinstance(metric, dict):
                        tile_total_before += int(metric.get('ttile', 0))
                        tile_total_after += int(metric.get('rtile', 0))

                    for j, c2 in enumerate(newFPConfig):
                        listfile = cseqenv.listfile + '.part%s_%s' % (i, j)
                        seqFileList.append(listfile)
                        task_args = (cseqenv, schedulingConfig, partitionFuncConfig, c, c2, i, j, seqfile, cachedOutput, cachedparams, dumpEnv, listfile)
                        tasks.append(task_args)

                try:
                    with open(outputFPConfig, 'w') as json_file:
                        json.dump(all_newFPConfigs, json_file, separators=(',', ':'))
                    print("All newFPConfigs successfully saved to %s" % outputFPConfig)
                except IOError as e:
                    print("Failed to save newFPConfigs to %s: %s" % (outputFPConfig, e))

                _log_ssr_metric(
                    cseqenv,
                    'mode_summary',
                    tsche=getattr(cseqenv, 'metric_tsche', 'NA'),
                    rsche=getattr(cseqenv, 'metric_rsche', 'NA'),
                    ttile=tile_total_before,
                    rtile=tile_total_after
                )
        # Context-bounded only
        elif cseqenv.schedulingConfigFile != '' and cseqenv.partitionFuncConfigFile == '':
            gen_mode = 'sub'
            for i, c in enumerate(schedulingConfig):
                listfile = cseqenv.listfile + '.part%s' % i
                seqFileList.append(listfile)
                generateSub(cseqenv, schedulingConfig, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile)
        # Partition function only
        elif cseqenv.schedulingConfigFile == '' and cseqenv.partitionFuncConfigFile != '':
            gen_mode = 'part'
            for i, c in enumerate(partitionFuncConfig):
                listfile = cseqenv.listfile + '.part%s' % i
                seqFileList.append(listfile)
                generate(cseqenv, partitionFuncConfig, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile)
        else:
            print ('error: no config file')
            sys.exit(0)

        if gen_mode == 'subfunc':
            if len(tasks) == 0:
                print("No tasks to execute.")
                sys.exit(0)
            for task_args in tasks:
                if not cseqenv.bootstrap_only and gen_mode != 'subfunc_worker_part':
                    generateSubFunc(*task_args)
        elif gen_mode == 'subfunc_worker_part':
            if len(tasks) == 0:
                print("No tasks to execute.")
                sys.exit(0)
            for task_args in tasks:
                parallelGenerateSubFunc(*task_args)
                

        endtime = time.time()
        print ("generate_time: %0.3f" % (endtime - starttime))


        # Merge list files to one file
        # clean configFile list
        bin.utils.combineList(seqFileList, cseqenv.listfile)
        keepFiles = False
        if not keepFiles:
            for f in seqFileList:
                try:
                    os.remove(f)
                except OSError as e:
                    print str(e)

    return



if __name__ == "__main__":
    main()

