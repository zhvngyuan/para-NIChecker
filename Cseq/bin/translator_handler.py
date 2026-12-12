# -*- coding: utf-8 -*-
import os
import os.path
import sys
import subprocess
import shlex
import re
import multiprocessing
import time
import uuid
import json
import pipes
import shutil
import glob

import utils
VERSION = "2016.12.07"
"""

Objectives:
    Translators handler here

Prerequisites:

TODO:
    - Add translation for CPA checker
    - translator for cluster jobs


Changelog:
    2017.09.06  add option to limit generating file after reading configuration file
    2016.10.07  add option to stop when need only want to generate configuration files (see env['config-only'])
    2016.09.15  Make commandline compatible with lazy-cseq command line options
    2016.06.13  Add RTOS option
    2015.07.21  Change to os.path for the sack of pyinstaller
    2015.06.19  Fix some call to missing parameter (logger)
    2015.02.02  Code refactory
    2015.01.31  Add version of parallel-generator (help improving the performance)
    2015.01.20  Add calls to translator for SAFE and UNSAFE strategy of swarm
    2015.01.02  Adapt Lazy-cseq version 1.0 (supporting line mapping)
    2014.12.12  Initial version

"""


def _cseq_root():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))


def _shell_join(tokens):
    return ' '.join([pipes.quote(t) for t in tokens])


def _absolutize_cmdline_script(cmdline):
    try:
        tokens = shlex.split(cmdline)
    except ValueError:
        return cmdline
    if len(tokens) == 0:
        return cmdline
    script = tokens[0]
    if not os.path.isabs(script) and script.endswith('.py'):
        candidate = os.path.join(_cseq_root(), os.path.basename(script))
        if os.path.exists(candidate):
            tokens[0] = candidate
            return _shell_join(tokens)
    return cmdline


def _extract_option_value(cmdline, opt):
    try:
        tokens = shlex.split(cmdline)
    except ValueError:
        return ''
    for i, t in enumerate(tokens):
        if t == opt and i + 1 < len(tokens):
            return tokens[i + 1]
    return ''


def _replace_option_value(cmdline, opt, new_value):
    try:
        tokens = shlex.split(cmdline)
    except ValueError:
        return cmdline
    for i, t in enumerate(tokens):
        if t == opt and i + 1 < len(tokens):
            tokens[i + 1] = new_value
            return _shell_join(tokens)
    return cmdline


def _json_entry_count(path):
    if not path or not os.path.exists(path):
        return -1
    try:
        with open(path, 'r') as f:
            data = json.load(f)
        if isinstance(data, dict) or isinstance(data, list):
            return len(data)
    except Exception:
        pass
    return -1


def _count_lines(path):
    if not path or not os.path.exists(path):
        return -1
    c = 0
    with open(path, 'r') as f:
        for _ in f:
            c += 1
    return c


def _resolve_listfile_from_cmdline(cmdline):
    """Return absolute path for -Z (instance list) as given to the child; used for post-run stats."""
    rel = _extract_option_value(cmdline, '-Z')
    if not rel:
        return ''
    return os.path.abspath(rel)


def _listfile_state_for_log(path):
    """
    Return (line_count, reason_code, abs_path) for worker-end diagnostics.
    reason_code: ok | empty_file | missing_file | unreadable | no_Z_option
    """
    if not path or not str(path).strip():
        return 0, 'no_Z_option', ''
    ap = os.path.abspath(path)
    if not os.path.exists(ap):
        return 0, 'missing_file', ap
    try:
        c = _count_lines(ap)
    except (IOError, OSError):
        return 0, 'unreadable', ap
    if c < 0:
        return 0, 'unreadable', ap
    if c == 0:
        return 0, 'empty_file', ap
    return c, 'ok', ap


def _path_under_nichecker_parallel(path):
    ap = os.path.normpath(os.path.abspath(path))
    # Windows + POSIX: path segment _nichecker_parallel
    parts = ap.split(os.sep)
    return '_nichecker_parallel' in parts


def _relay_ssr_metric_lines(*streams):
    """
    Forward SSR_METRIC and SSR_TILE_FILTER_TIME lines from captured child
    stdout/stderr to current process stdout (which nichecker redirects to output.log).
    """
    for stream in streams:
        if not stream:
            continue
        try:
            lines = stream.splitlines()
        except Exception:
            continue
        for line in lines:
            if line.startswith('SSR_METRIC ') or line.startswith('SSR_TILE_FILTER_TIME '):
                sys.stdout.write(line.rstrip('\n') + '\n')
    try:
        sys.stdout.flush()
    except Exception:
        pass


def _json_mapping_empty(path):
    """True when path is a JSON object or list with no entries. None if unreadable."""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'r') as handle:
            data = json.load(handle)
    except (IOError, ValueError):
        return None
    if isinstance(data, (dict, list)):
        return len(data) == 0
    return None


def _raise_no_sequential_program(listfile_filename):
    # combinedAnalysis treats a missing swarm_instances.list as "no sequential
    # program": record SAFE and continue with the next task.
    raise IOError(2, 'No sequential program', listfile_filename)


def _precheck_part_lists(listFileList, parallel_merge=False):
    existing_parts = []
    missing_parts = []
    all_paths = []
    for lf in listFileList:
        if not os.path.exists(lf):
            missing_parts.append(lf)
            continue
        existing_parts.append(lf)
        with open(lf, 'r') as f:
            lines = [x.strip() for x in f.readlines() if x.strip()]
        # print("[parallel-gen][pre-merge] part=%s lines=%s" % (lf, len(lines)))
        all_paths.extend(lines)

    total_lines = len(all_paths)
    unique_paths = len(set(all_paths))
    duplicate_lines = total_lines - unique_paths
    missing_paths = [p for p in set(all_paths) if not os.path.exists(p)]
    not_in_ws = []
    if parallel_merge:
        for p in set(all_paths):
            if not p or p in missing_paths:
                continue
            if not _path_under_nichecker_parallel(p):
                not_in_ws.append(p)
    # print("[parallel-gen][pre-merge] total_lines=%s unique_paths=%s duplicate_lines=%s missing_output_paths=%s" % (
    #     total_lines, unique_paths, duplicate_lines, len(missing_paths)))
    if parallel_merge:
        # print("[parallel-gen][pre-merge] instance_paths_not_under__nichecker_parallel=%s" % len(not_in_ws))
        if not_in_ws:
            print("[parallel-gen][ERROR] merge blocked: %s instance path(s) are not under a _nichecker_parallel workspace (expected worker-generated absolute paths)" % len(not_in_ws))
            for p in not_in_ws[:30]:
                print(p)
            sys.exit(2)
    if missing_parts:
        print("[parallel-gen][WARN] missing part list file(s):")
        for f in missing_parts:
            print(f)
    if duplicate_lines > 0:
        print("[parallel-gen][WARN] duplicate instance paths detected before merge")
    if missing_paths:
        print("[parallel-gen][WARN] list contains non-existing instance path(s)")
        for p in missing_paths[:20]:
            print(p)
    return existing_parts


def _update_peak_kb(env, key, candidate):
    try:
        c = int(candidate)
    except (TypeError, ValueError):
        c = 0
    if c < 0:
        c = 0
    prev = env.get(key, 0)
    try:
        prev = int(prev)
    except (TypeError, ValueError):
        prev = 0
    if c > prev:
        env[key] = c


def _print_gen_peak(env, mode, peak_kb):
    try:
        peak = int(peak_kb)
    except (TypeError, ValueError):
        peak = 0
    if peak < 0:
        peak = 0
    _update_peak_kb(env, 'peak-gen-kb', peak)
    print("[mem][gen][%s] peak: %.2f MB" % (mode, peak / 1024.0))
    sys.stdout.flush()


def _extract_memory_mb_from_output(text):
    if text is None:
        return None
    matches = re.findall(r"memory:\s*([0-9]+(?:\.[0-9]+)?)\s*MB", text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except (TypeError, ValueError):
        return None


def _extract_stage_peak_mb(text, stage_tag):
    if text is None:
        return None
    pattern = r"\[mem\]\[%s\]\[sequential\]\s+peak:\s*([0-9]+(?:\.[0-9]+)?)\s*MB" % re.escape(stage_tag)
    matches = re.findall(pattern, text)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except (TypeError, ValueError):
        return None


def _strip_stage_peak_line(text, stage_tag):
    if text is None:
        return ''
    pattern = r"(?m)^\[mem\]\[%s\]\[sequential\]\s+peak:\s*[0-9]+(?:\.[0-9]+)?\s*MB\s*\n?" % re.escape(stage_tag)
    return re.sub(pattern, '', text)


def step1SetupCMD(env, inputfile, isSwarm=False, logger=None):
    if env['verbose']:
        print ("\ninput:  %s") % (inputfile)
    # Call indepently (doesn't matter when it gets called)
    # Real path os this file
    cmdline = os.path.dirname(sys.argv[0]) + '/'
    if env['swarm-translator'] != '':
        cmdline += env['swarm-translator']
    else:
        import config
        if isSwarm:
            cmdline += config.relpath['swarmtranslator']
        else:
            cmdline += config.relpath['translator']

    #此处增加条件分支，根据nichecker要设置的不同模式
    if env['subScheduler'] and env['funcPartition']:
        cmdline = './cseq-SubFunc.py'
    elif env['funcPartition'] and not env['subScheduler']:
        cmdline = './cseq-SubFunc.py'
    elif env['subScheduler'] and not env['funcPartition']:
        cmdline = './cseq-Sub.py'
    else:
        cmdline = './cseq.py'
    # print(cmdline)

    cmdline += ' -i %s --rounds %s --backend %s --error-label %s' % (
        str(inputfile), str(env['rounds']),
        env['backend'], env['error-label'])
    cmdline += ' --unwind ' + str(env['unwind'])
    cmdline += ' --contexts %s --cores %s' % (env['contexts'], env['cores'])

    # Mind CIL feature
    if env['forunwind'] != 0:
        cmdline += '  --unwind-for ' + str(env['forunwind'])
    if env['whileunwind'] != 0:
        cmdline += ' --unwind-while ' + str(env['whileunwind'])
    if env['soft-unwind-max'] != 0:
        cmdline += ' --unwind-for-max ' + str(env['soft-unwind-max'])
    if env['softunwindbound']:
        cmdline += ' --softunwindbound'
    # Enable debug
    # if env['debug']:
    #     cmdline += ' -D'
    if env['deadlock']:
        cmdline += ' --deadlock'
    if env['keepstaticarray']:
        cmdline += ' --keepstaticarray'
    if env['donotcheckvisiblepointer']:
        cmdline += ' --donotcheckvisiblepointer'
    if env['explode-pc']:
        cmdline += ' --decomposepc'
    # if env['robin']:
    #     cmdline += ' --robin'
    # else:
    #     cmdline += ' --norobin'
    if env['chain'] != '':
        cmdline += ' -l %s' % env['chain']
    if env['suffix'] != '':
        cmdline += ' --suffix %s' % env['suffix']
    if env['wmm']:    # for wmm generator only
        cmdline += ' --wmm '
    if env['svcomp']:
        cmdline += ' --svcomp '
    if env['cex']:
        if env['analysis-mode'] == "normal":
            cmdline += ' --cex '
            if env['stop-on-fail']:
                cmdline += ' --stop-on-fail '
        else:
            cmdline += ' --dump-env '
    # elif env['force-chain']:   # If chain is not set and force-chain is applied
    #     cmdline += ' --force-chain'
    # if env['main-argc'] != 1:
    #     cmdline += ' --main-argc %s' % env['main-argc']
    # if env['main-argv'] != 'program':
    #     cmdline += ' --main-argv %s' % env['main-argv']

    return cmdline


def step2GetThreadLines(env, cmdline, inputfile, verbose=True):
    p = subprocess.Popen(shlex.split(cmdline + ' -Y'), stdout=subprocess.PIPE)
    out, err = p.communicate()
    cseqanswer = p.returncode
    logfile = inputfile + '.threadline'
    utils.saveFile(logfile, out)

    if env['verbose']:
        print "cmd:    " + cmdline + ' -Y'

    ''' now check that the sequentialisation went fine '''
    if cseqanswer != 0:   # doesn't well
        if env['verbose']:
            print "\n       (unable to sequentialise input file  -  see below for details)\n"
        if env['verbose']:
            print utils.colors.BLACK + '- ' * 32
        with open(logfile) as file:
            data = file.read()
            print data,
        if env['verbose']:
            print utils.colors.BLACK + '- ' * 32 + utils.colors.NO + '\n'
        if env['verbose']:
            print utils.colors.YELLOW + "        UNKNOWN\n" + utils.colors.NO

        return '', False
    else:     # Sequentialization went well
        # Print thread lines of each thread
        if verbose:
            print out
            sys.stdout.flush()
        return out, True

    

def step3GenerateConfigFileNormalPercentage(env, out, configFilename, logger=None):
    # Parse configuration file
    if env['automatic']:
        # Create a generator
        configGen = utils.ConfigGeneratorPercentage(out, env['window-percent'], env['picked-window'], env['instances-limit'], consecutive=(not env['scatter']), double=env['shifted-window'], skiplist=env['skip-thread'])
        # Overwrite configuration file
        configGen.generatingConfigPercentage(configFilename, softLimit=env['soft-limit'], hardLimit=env['hard-limit'], randomness=(not env['no-random']), start=env['start-sample'])
    else:
        f = open(configFilename)
        logger.logging(f.read(), 2)
        f.close()
        logger.writelog()


def step3GenerateConfigFileNormalWMM(env, out, configFilename, logger=None):
    # Parse configuration file
    if env['automatic']:
        # Create a generator
        configGen = utils.ConfigGeneratorWMM(out, env['window-length'], env['picked-window'], env['wmm-l'], env['wmm-p'], env['instances-limit'], consecutive=(not env['scatter']), double=env['shifted-window'], WMMdouble=env['wmm-double'], skiplist=env['skip-thread'])
        # Overwrite configuration file
        configGen.generatingConfigWMM(configFilename, softLimit=env['soft-limit'], hardLimit=env['hard-limit'])
    else:
        f = open(configFilename)
        logger.logging(f.read(), 2)
        f.close()
        logger.writelog()


def step3GenerateConfigFileNormal(env, out, configFilename, logger=None):
    # Parse configuration file
    if env['automatic']:
        # Create a generator
        # print('translator_handler.func_step3GenerateConfigFileNormal')

        configGen = utils.ConfigGenerator(out, env['window-length'], env['picked-window'],
            env['instances-limit'], consecutive=(not env['scatter']),
            double=env['shifted-window'], skiplist=env['skip-thread'])
        print env['window-length'], env['picked-window'], env['instances-limit'], not env['scatter'], env[
            'shifted-window'], env['skip-thread']
        # Overwrite configuration file
        configGen.generatingConfig(configFilename, softLimit=env['soft-limit'],
            hardLimit=env['hard-limit'], randomness=(not env['no-random']), start=env['start-sample'])
        print env['soft-limit'], env['hard-limit'], not env['no-random'], env['start-sample']
    else:
        f = open(configFilename)
        logger.logging(f.read(), 2)
        f.close()
        logger.writelog()

def step3GenerateConfigFileSA(env, out, configFilename, logger=None):
    print "Generating configuration file..."
    sys.stdout.flush()
    configGen = utils.ConfigGenerator(out, 1, 1, env['instances-limit'])   # Only one context switch
    configGen.generatingConfig(configFilename, softLimit=env['soft-limit'], hardLimit=0)  # pick the first 100000
    print "... done."
    sys.stdout.flush()


def step3GenerateConfigFileEX(env, out, configFilename, logger=None):
    print "Generating configuration file..."
    sys.stdout.flush()
    info = utils.threadLinesToDict(out)
    numInstance = 0
    result = True
    if env['strategy'] == 'quarter':
        print "strategy 1: window size is a quarter of original thread lines"
        numInstance, result = utils.generatingConfigQuarterSizeInstance(info, configFilename)
    elif env['strategy'] == 'half':
        print "strategy 2: window size is a half of original thread lines"
        numInstance, result = utils.generatingConfigHalfSizeInstance(info, configFilename, pickWindow=1)
    else:
        print "strategy 3: window size is set manually with window size %s and pick %s" % (
            env['window-length'], env['picked-window'])
        configGen = utils.ConfigGenerator(out, env['window-length'], env['picked-window'], env['instances-limit'], consecutive=(not env['scatter']), double=env['shifted-window'], skiplist=env['skip-thread'])
        numInstance, result = configGen.generatingConfig(configFilename, softLimit=env['soft-limit'], hardLimit=env['hard-limit'])
    print "... done."
    sys.stdout.flush()
    return numInstance


def step3GenerateConfigFileEXFollowup(env, configDict, configFilename, logger=None):
    print "Generating configuration file..."
    sys.stdout.flush()
    numInstance = 0
    result = True
    if env['strategy'] == 'quarter':
        numInstance, result = utils.generatingConfigHalfSizeInstance(configDict, configFilename, pickWindow=2, instancesLimit=env['instances-limit'])
    elif env['strategy'] == 'half':
        numInstance, result = utils.generatingConfigHalfSizeInstance(configDict, configFilename, pickWindow=1, instancesLimit=env['instances-limit'])
    else:
        numInstance, result = utils.generatingConfigHalfSizeInstance(configDict, configFilename, env['picked-window'], instancesLimit=env['instances-limit'])
    print "... done."
    sys.stdout.flush()
    return numInstance


def step3ABuildNewConfig(candidateList, cached):
    configDict = utils.parseConfig(cached['configFile'])
    newConfigDict = {}
    # filter candidate form candidate list
    for candidate in candidateList:
        # Get instances name:
        samplename = candidate[candidate.rfind('_')+1:]    # Strip filename and instance
        samplename = samplename[:-2]  # strip .c and find sample name
        # pick the sample
        if samplename in configDict:
            newConfigDict[samplename] = configDict[samplename]
        else:
            print "There is something wrong with the configuration file"
            sys.exit(2)
    return newConfigDict


def filterCandidates(env, entryList):
    candidateList = {}
    for l in entryList:
        entry = l.split(',')
        samplename = entry[0].strip()
        outcome = entry[1].strip()
        timeout = int(float(entry[2].strip()))
        icon = ''
        if outcome == 'TRUE':
            icon = 't'
        elif outcome == 'FALSE':
            icon = 'f'
        elif outcome == 'UNKNOWN':
            icon = 'u'
        elif outcome == 'TIMEOUT':
            icon = 'o'
        else:
            print "The instances could not have been sequentialised."
            sys.exit(2)
        if icon in env['pOption']:
            lstr = 'p%sl' % icon
            ustr = 'p%su' % icon
            lowerBound = env['pl'] if env[lstr] == -1 else env[lstr]
            upperBound = env['pu'] if env[ustr] == -1 else env[ustr]
            if (timeout >= lowerBound and timeout <= upperBound):
                candidateList[samplename] = timeout
    return candidateList


def step3ABuildNewConfigSelective(env, candidateFile, configFile):
    configDict = utils.parseConfig(configFile)
    newConfigDict = {}
    # filter candidate form candidate list
    with open(candidateFile, "r") as inFile:
        entryList = list(inFile)

    bestTimeout = 31536000  # A year
    candidateList = filterCandidates(env, entryList)
    for candidate in candidateList:
        # Get instances name:
        samplename = candidate[candidate.rfind('_')+1:]    # Strip filename and instance
        if bestTimeout > candidateList[candidate]:
            bestTimeout = candidateList[candidate]
        samplename = samplename[:-2]  # strip .c and find sample name
        # pick the sample
        if samplename in configDict:
            newConfigDict[samplename] = configDict[samplename]
        else:
            print "There is something wrong with the configuration file"
            sys.exit(2)

    env['bestTimeout'] = bestTimeout
    return newConfigDict


def step3ABuildNewConfigMultiple(candidatesList, configFile):
    configDict = utils.parseConfig(configFile)
    newConfigDict = {}
    for file in candidatesList:
        cList = utils.parseConfig(file)
        for candidate in cList:
            # Get instances name:
            samplename = candidate[candidate.rfind('_')+1:]    # Strip filename and instance
            samplename = samplename[:-2]  # strip .c and find sample name
            # pick the sample
            if samplename in configDict:
                newConfigDict[samplename] = configDict[samplename]
            else:
                print "There is something wrong with the configuration file"
                sys.exit(2)

    return newConfigDict


def translatingWorker(job):
    """job is (task_id, workspace_abspath, cmdline). One workspace per parallel generator task."""
    task_id, workspace, cmdline = job
    try:
        os.makedirs(workspace, 0o755)
    except OSError:
        pass
    child_env = os.environ.copy()
    child_env['NICHECKER_PARALLEL_TASK_ID'] = str(task_id)
    child_env['NICHECKER_PARALLEL_WORKSPACE'] = os.path.abspath(workspace)
    project_root = os.path.abspath(os.path.join(_cseq_root(), os.pardir))
    old_pp = child_env.get('PYTHONPATH', '')
    child_env['PYTHONPATH'] = project_root if not old_pp else (project_root + os.pathsep + old_pp)
    try:
        # print("[parallel-gen] task_id=%s workspace=%s worker_pid=%s" % (
        #     task_id, child_env['NICHECKER_PARALLEL_WORKSPACE'], os.getpid()))
        sys.stdout.flush()
    except Exception:
        pass
    cmdline = _absolutize_cmdline_script(cmdline)
    scheduling_template = _extract_option_value(cmdline, '-C')
    scheduling_cfg = scheduling_template
    scheduling_copy = ''
    if scheduling_template and not os.path.exists(scheduling_template):
        print("[parallel-gen][ERROR] task_id=%s missing scheduling template: %s" % (
            task_id, scheduling_template))
        return (task_id, 1, workspace, 0)
    if scheduling_template and os.path.exists(scheduling_template):
        scheduling_copy = os.path.join(child_env['NICHECKER_PARALLEL_WORKSPACE'],
                                       os.path.basename(scheduling_template).replace('.json', '.worker.json'))
        try:
            shutil.copy2(scheduling_template, scheduling_copy)
            cmdline = _replace_option_value(cmdline, '-C', scheduling_copy)
            scheduling_cfg = scheduling_copy
        except (IOError, OSError):
            print("[parallel-gen][ERROR] task_id=%s failed to create scheduling copy: %s" % (
                task_id, scheduling_copy))
            return (task_id, 1, workspace, 0)
    part_template = _extract_option_value(cmdline, '--part-config')
    part_cfg = part_template
    part_copy = ''
    if part_template and not os.path.exists(part_template):
        print("[parallel-gen][ERROR] task_id=%s missing part-config: %s" % (
            task_id, part_template))
        return (task_id, 1, workspace, 0)
    if part_template and os.path.exists(part_template):
        part_copy = os.path.join(child_env['NICHECKER_PARALLEL_WORKSPACE'],
                                 os.path.basename(part_template).replace('.json', '.worker.json'))
        try:
            shutil.copy2(part_template, part_copy)
            cmdline = _replace_option_value(cmdline, '--part-config', part_copy)
            part_cfg = part_copy
        except (IOError, OSError):
            print("[parallel-gen][ERROR] task_id=%s failed to create part-config copy: %s" % (
                task_id, part_copy))
            return (task_id, 1, workspace, 0)
    partition_cfg = _extract_option_value(cmdline, '-c')
    listfile = _resolve_listfile_from_cmdline(cmdline)
    if part_cfg:
        # print("[parallel-gen][worker-input] task_id=%s part_config=%s" % (task_id, part_cfg))
        pass
    # print("[parallel-gen][worker-start] origin=WORKER:%s func=translatingWorker cwd=%s workspace=%s scheduling_template=%s scheduling_copy=%s scheduling_read=%s scheduling_entries=%s partition_entries=%s listfile_abs=%s" % (
    #     task_id, os.getcwd(), child_env['NICHECKER_PARALLEL_WORKSPACE'],
    #     scheduling_template, scheduling_copy, scheduling_cfg,
    #     _json_entry_count(scheduling_cfg), _json_entry_count(partition_cfg), listfile))
    command = utils.Command(cmdline, env=child_env, cwd=workspace)
    out, err, retcode, memory = command.run(timeout=3600)
    _relay_ssr_metric_lines(out, err)
    if retcode != 0:
        err_preview = ''
        try:
            if err:
                err_preview = err[-600:]
            elif out:
                err_preview = out[-600:]
        except Exception:
            err_preview = ''
        print("[parallel-gen][ERROR] task_id=%s retcode=%s workspace=%s" % (
            task_id, retcode, child_env['NICHECKER_PARALLEL_WORKSPACE']))
        if err_preview:
            print("[parallel-gen][ERROR] output_tail=%s" % err_preview)
        sys.stdout.flush()
    produced_lines, z_reason, listfile_abs = _listfile_state_for_log(listfile)
    ws_abs = os.path.abspath(child_env['NICHECKER_PARALLEL_WORKSPACE'])
    inst_pat = os.path.join(ws_abs, '*__instance_*.c')
    n_instance_files = len(glob.glob(inst_pat))
    # print("[parallel-gen][worker-artifacts] origin=WORKER:%s func=translatingWorker workspace=%s instance_files=%s glob=%s" % (
    #     task_id, ws_abs, n_instance_files, inst_pat))
    # if produced_lines > 0 and n_instance_files == 0:
    #     print("[parallel-gen][WARN] listfile_lines=%s but instance_files=0 under workspace (check list-register vs instance-write)" % produced_lines)
    # print("[parallel-gen][worker-end] origin=WORKER:%s func=translatingWorker cwd=%s workspace=%s scheduling_template=%s scheduling_copy=%s scheduling_read=%s generated_instances=%s listfile_lines=%s listfile_abs=%s listfile_stat=%s retcode=%s" % (
    #     task_id, os.getcwd(), child_env['NICHECKER_PARALLEL_WORKSPACE'],
    #     scheduling_template, scheduling_copy, scheduling_cfg,
    #     produced_lines, produced_lines, listfile_abs, z_reason, retcode))
    return (task_id, retcode, workspace, memory)


def step4GenerateInstancesSub(env, cmdline, configFilename, listfileFilename, keepFiles=False):
    newConfigFilename = configFilename
    gen_peak_kb = 0
    # print("\033[31mThis is step4GenerateInstancesSub\033[0m")
    if env['generate-limit'] != 0:
        print("Limiting the number of instances: \033[91mutils.preprocessConfigFile\033[0m")
        print(env['generate-limit'])
        print(configFilename)
        newConfigFilename = utils.preprocessConfigFile(configFilename, env['generate-limit'])

    if env['parallel-generator']:
        print("\033[91mDistributing Generator\033[0m")
        configFileList = utils.distributingGenerators(newConfigFilename, env['generators'])
        listFileList = []
        jobList = []
        list_parent = os.path.dirname(os.path.abspath(listfileFilename))
        ws_root = os.path.join(list_parent, '_nichecker_parallel')
        try:
            os.makedirs(ws_root, 0o755)
        except OSError:
            pass
        for i, item in enumerate(configFileList):
            # print i, item
            newcmdline = cmdline + ' -C %s' % item
            lf = listfileFilename + '.part%s' % i
            listFileList.append(lf)
            newcmdline += ' -Z %s' % lf
            task_id = 'pg%d_%s' % (i, uuid.uuid4().hex[:12])
            workspace = os.path.join(ws_root, task_id)
            jobList.append((task_id, workspace, newcmdline))

        if env['config-only']:
            print os.path.abspath(configFilename)   # Easier to get filename and reapply them
            sys.exit(0)

        pool_size = env['generators']
        print 'in parallel with %s generators' % pool_size
        pool = multiprocessing.Pool(processes=pool_size)
        worker_results = pool.map(translatingWorker, jobList)
        pool.close()
        pool.join()
        failed = [r for r in worker_results if r[1] != 0]
        if failed:
            print("[parallel-gen] %s task(s) failed. Abort combining list files." % len(failed))
            for item in failed:
                print("[parallel-gen] failed task_id=%s retcode=%s workspace=%s" % (item[0], item[1], item[2]))
            sys.exit(2)
        mem_values = [r[3] for r in worker_results if len(r) > 3]
        if mem_values:
            gen_peak_kb = max(mem_values)
        existing_parts = _precheck_part_lists(listFileList)
        if len(existing_parts) == 0:
            print("[parallel-gen][ERROR] no part list file generated, abort.")
            sys.exit(2)
        # Merge list files to one file
        utils.combineList(existing_parts, listfileFilename)
        # clean configFile list
        if not keepFiles:
            for f in configFileList:
                try:
                    os.remove(f)
                except OSError as e:
                    print str(e)
    else:    # Normal generator
        # print("\033[91mNormal Generator\033[0m")
        if env['config-only']:
            sys.exit(0)
        newcmdline = cmdline + ' -C %s' % newConfigFilename
        newcmdline += ' -Z %s' % listfileFilename
        if env['verbose']:
            print newcmdline
        # Generating multiple instances
        # 调用cseq-subScheduler.py生成实例
        newcmdline = _absolutize_cmdline_script(newcmdline)
        command = utils.Command(newcmdline)
        out, err, code, memory = command.run(timeout=3600)
        _relay_ssr_metric_lines(out, err)
        if memory > gen_peak_kb:
            gen_peak_kb = memory
        if code != 0:
            print("[parallel-gen][ERROR] sequential generator failed retcode=%s" % code)
            # if err:
            #     print(err[-1200:])
            # elif out:
            #     print(out[-1200:])
            sys.exit(2)
        # print("\033[93mtranslator_handler.step4GenerateInstancesSub: newcmdline \033[0m \n%s" % newcmdline)
        # print("Print cseq-subScheduler.py out %s\n" % out)
    # _print_gen_peak(env, 'parallel' if env['parallel-generator'] else 'sequential', gen_peak_kb)
    print ("... done.\n")
    sys.stdout.flush()

'''
generate instances for context-bounded + function partitioning (call cseq-subScheduler.py)
'''
def step4GenerateInstancesSubFunc(env, cmdline, schedulingConfigFilename, partitionFuncConfigFilename, listfileFilename, keepFiles=False):
    newConfigFilenameSub = schedulingConfigFilename
    newConfigFilenameFunc = partitionFuncConfigFilename
    gen_peak_kb = 0
    # print("\033[31mThis is step4GenerateInstancesSubFunc\033[0m")
    if env['generate-limit'] != 0:
        print("Limiting the number of instances: \033[91mutils.preprocessConfigFile\033[0m")
        newConfigFilenameSub = utils.preprocessConfigFile(partitionFuncConfigFilename, env['generate-limit'])

    if env['parallel-generator']:
        pre_parallel_start = time.time()
        # Phase 1 (bootstrap): ensure scheduling/partition config files exist before distributing.
        missing_configs = []
        if not os.path.exists(schedulingConfigFilename):
            missing_configs.append(schedulingConfigFilename)
        if not os.path.exists(partitionFuncConfigFilename):
            missing_configs.append(partitionFuncConfigFilename)
        if missing_configs:
            print("[parallel-gen] bootstrap config generation...")
            # for cfg in missing_configs:
            #     print("[parallel-gen] missing config: %s" % cfg)
            bootstrap_list = listfileFilename + '.bootstrap'
            bootstrap_cmd = cmdline + ' --bootstrap-only -C %s -c %s -Z %s' % (
                schedulingConfigFilename, partitionFuncConfigFilename, bootstrap_list)
            # print("[parallel-gen][bootstrap] origin=BOOTSTRAP func=step4GenerateInstancesSubFunc cwd=%s workspace= scheduling_template=%s scheduling_copy= scheduling_read=%s scheduling_write=%s listfile=%s" % (
            #     os.getcwd(), schedulingConfigFilename, schedulingConfigFilename, schedulingConfigFilename, bootstrap_list))
            bootstrap_cmd = _absolutize_cmdline_script(bootstrap_cmd)
            bootstrap_env = os.environ.copy()
            bootstrap_env['NICHECKER_PARALLEL_TASK_ID'] = 'BOOTSTRAP'
            bootstrap_env['NICHECKER_PARALLEL_WORKSPACE'] = ''
            project_root = os.path.abspath(os.path.join(_cseq_root(), os.pardir))
            old_pp = bootstrap_env.get('PYTHONPATH', '')
            bootstrap_env['PYTHONPATH'] = project_root if not old_pp else (project_root + os.pathsep + old_pp)
            bootstrap_command = utils.Command(bootstrap_cmd, env=bootstrap_env)
            out, err, code, memory = bootstrap_command.run(timeout=3600)
            if memory > gen_peak_kb:
                gen_peak_kb = memory
            # print("[parallel-gen] bootstrap Done")
            if code != 0:
                print("[parallel-gen] bootstrap failed retcode=%s" % code)
                if err:
                    print(err[-1200:])
                elif out:
                    print(out[-1200:])
                sys.exit(2)
            if os.path.exists(bootstrap_list):
                try:
                    os.remove(bootstrap_list)
                except OSError:
                    pass
            if not os.path.exists(schedulingConfigFilename) or not os.path.exists(partitionFuncConfigFilename):
                print("[parallel-gen] bootstrap finished but required configs are still missing.")
                print("[parallel-gen] scheduling config exists: %s" % os.path.exists(schedulingConfigFilename))
                print("[parallel-gen] partition config exists: %s" % os.path.exists(partitionFuncConfigFilename))
                sys.exit(2)

            swarm_root = os.path.dirname(os.path.abspath(listfileFilename))
            leaked = glob.glob(os.path.join(swarm_root, '*__instance_*.c'))
            if leaked:
                print("[parallel-gen][ERROR] bootstrap must not create instance .c files; found under swarm root:")
                for p in leaked[:50]:
                    print("  %s" % p)
                sys.exit(2)

        # An empty reduced schedule means this variable/pattern has no
        # violation to generate. Do not distribute a newFPConfig.json left
        # by the previous task.
        config_dir = os.path.dirname(os.path.abspath(schedulingConfigFilename))
        if env.get('useSSR'):
            reduced_path = os.path.join(config_dir, 'reducedConfig.json')
            if _json_mapping_empty(reduced_path) is True:
                print("[parallel-gen] no violation schedule after reduction; skip instance generation")
                sys.stdout.flush()
                _raise_no_sequential_program(listfileFilename)

        # print("\033[91mDistributing Generator\033[0m\n")
        newFPConfig = os.path.join(config_dir, 'tileSelectionConfig', 'newFPConfig.json')

        # distributeSchedulingCfg = newConfigFilenameSub
        distributeSchedulingCfg = newFPConfig
        # 切分 schedulingConfigFilename。
        partConfigFileList = utils.distributingGenerators(distributeSchedulingCfg, env['generators'])
        if len(partConfigFileList) == 0 and _json_mapping_empty(newFPConfig) is True:
            print("[parallel-gen] tile filter left no sequential program; skip instance generation")
            sys.stdout.flush()
            _raise_no_sequential_program(listfileFilename)
        if env['useSSR']:
            reducedConfig = os.path.join(os.path.dirname(os.path.abspath(newConfigFilenameSub)), 'reducedConfig.json')
            newConfigFilenameSub = reducedConfig
        listFileList = []
        jobList = []
        list_parent = os.path.dirname(os.path.abspath(listfileFilename))
        ws_root = os.path.join(list_parent, '_nichecker_parallel')
        try:
            os.makedirs(ws_root, 0o755)
        except OSError:
            pass
        for i, item in enumerate(partConfigFileList):
            lf = listfileFilename + '.part%s' % i
            listFileList.append(lf)          
            task_id = 'pg%d_%s' % (i, uuid.uuid4().hex[:12])
            workspace = os.path.join(ws_root, task_id)
            newcmdline = cmdline + ' --worker-generate -C %s' % newConfigFilenameSub
            newcmdline += ' --part-config %s' % item
            newcmdline += ' -Z %s' % lf  
            jobList.append((task_id, workspace, newcmdline))
        if env['config-only']:
            print (os.path.abspath(schedulingConfigFilename))   # Easier to get filename and reapply them
            sys.exit(0)

        # pool_size = env['generators']
        pool_size = min(int(env['generators']), len(partConfigFileList))
        print ('in parallel with %s generators' % pool_size)
        pre_parallel_elapsed = time.time() - pre_parallel_start
        print("[parallel-gen] pre-parallel setup time: %.3f s" % pre_parallel_elapsed)

        pool = multiprocessing.Pool(processes=pool_size)
        worker_results = pool.map(translatingWorker, jobList)
        pool.close()
        pool.join()
        failed = [r for r in worker_results if r[1] != 0]
        if failed:
            print("[parallel-gen] %s task(s) failed. Abort combining list files." % len(failed))
            for item in failed:
                print("[parallel-gen] failed task_id=%s retcode=%s workspace=%s" % (item[0], item[1], item[2]))
            sys.exit(2)
        mem_values = [r[3] for r in worker_results if len(r) > 3]
        if mem_values:
            gen_peak_kb = max(gen_peak_kb, max(mem_values))
        existing_parts = _precheck_part_lists(listFileList, parallel_merge=True)
        if len(existing_parts) == 0:
            print("[parallel-gen][ERROR] no part list file generated, abort.")
            sys.exit(2)
        # Merge list files to one file
        utils.combineList(existing_parts, listfileFilename)
        _mc = _count_lines(listfileFilename)
        merged_n = _mc if _mc >= 0 else 0
        # print("[verify-input] stage=after_parallel_merge func=step4GenerateInstancesSubFunc merged_list_abs=%s lines=%s" % (
        #     os.path.abspath(listfileFilename), merged_n))
        # clean configFile list
        if not keepFiles:
            for f in partConfigFileList:
                try:
                    os.remove(f)
                except OSError as e:
                    print (str(e))
    # Normal generator
    else:    
        # print("\033[91mNormal Generator\033[0m")
        if env['config-only']:
            sys.exit(0)
        if env['subScheduler']:
            newcmdline = cmdline + ' -C %s' % newConfigFilenameSub
        if env['funcPartition']:
            newcmdline += ' -c %s' % newConfigFilenameFunc
        newcmdline += ' -Z %s' % listfileFilename
        if env['verbose']:
            print (newcmdline)
        # print("\033[93mtranslator_handler.step4GenerateInstancesSub: newcmdline \033[0m \n%s" % newcmdline)
        # Generating multiple instances
        # 调用cseq-SubFunc.py生成实例
        newcmdline = _absolutize_cmdline_script(newcmdline)
        # print(newcmdline)
        command = utils.Command(newcmdline)
        out, err, code, memory = command.run(timeout=3600)
        _relay_ssr_metric_lines(out, err)
        if memory > gen_peak_kb:
            gen_peak_kb = memory
        if code != 0:
            print("[parallel-gen][ERROR] sequential subfunc generator failed retcode=%s" % code)
            if err:
                print(err[-1200:])
            elif out:
                print(out[-1200:])
            sys.exit(2)
        
    _print_gen_peak(env, 'parallel' if env['parallel-generator'] else 'sequential', gen_peak_kb)
    print ('... done.\n')
    sys.stdout.flush()

def step4GenerateInstances(env, cmdline, configFilename, listfileFilename, keepFiles=False):
    newConfigFilename = configFilename
    gen_peak_kb = 0
    # print("This is step4GenerateInstances")
    # print(configFilename)
    if env['generate-limit'] != 0:
        newConfigFilename = utils.preprocessConfigFile(configFilename, env['generate-limit'])

    if env['parallel-generator']:
        configFileList = utils.distributingGenerators(newConfigFilename, env['generators'])
        listFileList = []
        jobList = []
        list_parent = os.path.dirname(os.path.abspath(listfileFilename))
        ws_root = os.path.join(list_parent, '_nichecker_parallel')
        try:
            os.makedirs(ws_root, 0o755)
        except OSError:
            pass
        for i, item in enumerate(configFileList):
            # print i, item
            newcmdline = cmdline + ' -C %s' % item
            lf = listfileFilename + '.part%s' % i
            listFileList.append(lf)
            newcmdline += ' -Z %s' % lf
            task_id = 'pg%d_%s' % (i, uuid.uuid4().hex[:12])
            workspace = os.path.join(ws_root, task_id)
            jobList.append((task_id, workspace, newcmdline))

        if env['config-only']:
            print os.path.abspath(configFilename)   # Easier to get filename and reapply them
            sys.exit(0)

        pool_size = env['generators']
        print 'in parallel with %s generators' % pool_size
        pool = multiprocessing.Pool(processes=pool_size)
        worker_results = pool.map(translatingWorker, jobList)
        pool.close()
        pool.join()
        failed = [r for r in worker_results if r[1] != 0]
        if failed:
            print("[parallel-gen] %s task(s) failed. Abort combining list files." % len(failed))
            for item in failed:
                print("[parallel-gen] failed task_id=%s retcode=%s workspace=%s" % (item[0], item[1], item[2]))
            sys.exit(2)
        mem_values = [r[3] for r in worker_results if len(r) > 3]
        if mem_values:
            gen_peak_kb = max(mem_values)
        existing_parts = _precheck_part_lists(listFileList)
        if len(existing_parts) == 0:
            print("[parallel-gen][ERROR] no part list file generated, abort.")
            sys.exit(2)
        # Merge list files to one file
        utils.combineList(existing_parts, listfileFilename)
        # clean configFile list
        if not keepFiles:
            for f in configFileList:
                try:
                    os.remove(f)
                except OSError as e:
                    print str(e)
    else:    # Normal generator
        if env['config-only']:
            sys.exit(0)
        newcmdline = cmdline + ' -c %s' % newConfigFilename
        newcmdline += ' -Z %s' % listfileFilename
        # print (newcmdline)
        if env['verbose']:
            print (newcmdline)
        # Generating multiple instances
        newcmdline = _absolutize_cmdline_script(newcmdline)
        command = utils.Command(newcmdline)
        out, err, code, memory = command.run(timeout=3600)
        if memory > gen_peak_kb:
            gen_peak_kb = memory
        if code != 0:
            print("[parallel-gen][ERROR] sequential generator failed retcode=%s" % code)
            if err:
                print(err[-1200:])
            elif out:
                print(out[-1200:])
            sys.exit(2)

    _print_gen_peak(env, 'parallel' if env['parallel-generator'] else 'sequential', gen_peak_kb)
    print ('... done.\n')
    sys.stdout.flush()


def step5GetFileListNormal(listFile):
    seqfileList = []
    flist = open(listFile)
    text = flist.read()
    for line in text.splitlines():
        seqfileList.append(line)
    flist.close()
    return seqfileList, True


def step5GetFileListDistributed(listFile, descDict, numInstance, workers=1, cluster=False):
    numInstancePerWorker = int(numInstance/workers+1)
    instancesList = []
    with open(listFile) as ins:
        instancesList = ins.readlines()
    jobList = utils.chunk(instancesList, numInstancePerWorker)
    descDict['currIter']['instancesList'] = []
    descDict['currIter']['candidatesList'] = []
    for index, job in enumerate(jobList):
        jobName = listFile + '.div%s' % index
        cList = listFile + '.div_candidatesL%s' % index
        descDict['currIter']['instancesList'].append(jobName)  # Designated this job
        descDict['currIter']['candidatesList'].append(cList)
        with open(jobName, "w") as out:
            for i in job:
                if i is not None:
                    out.write(i)


def callTranslatorNormal(env, inputfile, logger=None):
    cmdline = step1SetupCMD(env, inputfile, isSwarm=False, logger=logger)
    print("translator_handler.callTranslatorNormal:cmd")
    print(cmdline)

    if env['verbose']:
        print "cmd:    " + cmdline
    # Calling translator
    starttime = time.time()
    p = subprocess.Popen(shlex.split(cmdline), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.communicate()
    # if env['debug']:
    #     print err
    cseqanswer = p.returncode

    # Set output file name
    dirname, filename = os.path.split(os.path.abspath(inputfile))
    outputfile = dirname + '/_cs_' + filename
    if env['outputfile'] != '':
        outputfile = env['outputfile']

    if env['verbose']:
        print "outputfile:    " + outputfile

    if env['verbose']:
        print "result:    "

    combined_output = (out if out is not None else '') + '\n' + (err if err is not None else '')
    gen_mb = _extract_stage_peak_mb(combined_output, 'gen')
    if gen_mb is not None:
        _update_peak_kb(env, 'peak-gen-kb', int(gen_mb * 1024.0))
    visible_output = _strip_stage_peak_line(combined_output, 'gen')
    print visible_output
    mem_mb = _extract_memory_mb_from_output(combined_output)
    if mem_mb is not None:
        mem_kb = int(mem_mb * 1024.0)
        _update_peak_kb(env, 'peak-verify-kb', mem_kb)
        print("[mem][verify][sequential] peak: %.2f MB" % mem_mb)
        sys.stdout.flush()


    # save sequential file to output
    utils.saveFile(outputfile, out)

    success = True
    ''' now check that the sequentialisation went fine '''
    if cseqanswer != 0:
        if env['verbose']:
            print "\n       (unable to sequentialise input file  -  see below for details)\n"
        if env['verbose']:
            print utils.colors.RED + '- ' * 32
        with open(outputfile) as file:
            data = file.read()
            print data,
        if env['verbose']:
            print utils.colors.RED + '- ' * 32 + utils.colors.NO + '\n'
        if env['verbose']:
            print utils.colors.YELLOW + "        UNKNOWN\n" + utils.colors.NO
        success = False
    

    return outputfile, success


def callTranslatorSwarmPercentage(env, inputfile, logger=None):
    # setting up cmd
    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)
    # get thread lines
    out, result = step2GetThreadLines(env, cmdline, inputfile)
    if not result:
        return out, result
    else:
        if env['showcs']:   # Exit if this is the only job require to do
            # Extra feature, generating a configuration file for manual controlling context switch
            print "Now generating manual configuration file..."
            sys.stdout.flush()
            configFile = inputfile[:-2] + '_manual_config.json'
            configGen = utils.ConfigGenerator(out, 2, 1, 100)
            configGen.generatingManualConfig(configFile)
            print "...done"
            sys.stdout.flush()
            logger.writelog()
            sys.exit(0)
        # Generating configuration file
        if env['configFile'] == '':
            print "[Swarm by percentage settings] Automatic creating configuration file..."
            if not env['automatic']:
                print 'Please set -A option if you want to automatically generate instances'
                sys.exit(2)
            env['configFile'] = inputfile[:-2] + '_auto_config%s.json' % env['suffix']
        configFile = env['configFile']
        print "Generate configuration file..."
        step3GenerateConfigFileNormalPercentage(env, out, configFile, logger)
        print "... done."
        # Generating instances
        if env['instances-limit'] == 0:
            print "Generating instances with no limit"
        else:
            print "Generating instances with limit %s" % env['instances-limit']
        dirname, filename = os.path.split(os.path.abspath(inputfile))
        swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
        listFile = swarmdirname + 'swarm_instances.list'
        step4GenerateInstances(env, cmdline, configFile, listFile)
        # Get file list
        return step5GetFileListNormal(listFile)


def callTranslatorSwarmWMM(env, inputfile, logger=None):
    # setting up cmd
    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)
    # get thread lines
    out, result = step2GetThreadLines(env, cmdline, inputfile)
    if not result:
        return out, result
    else:
        if env['showcs']:   # Exit if this is the only job require to do
            # Extra feature, generating a configuration file for manual controlling context switch
            print "Now generating manual configuration file..."
            sys.stdout.flush()
            configFile = inputfile[:-2] + '_manual_config.json'
            configGen = utils.ConfigGenerator(out, 2, 1, 100)
            configGen.generatingManualConfig(configFile)
            print "...done"
            sys.stdout.flush()
            logger.writelog()
            sys.exit(0)
        # Generating configuration file
        if env['configFile'] == '':
            print "[Swarm for WMM] Automatic creating configuration file..."
            if not env['automatic']:
                print 'Please set -A option if you want to automatically generate instances'
                sys.exit(2)
            env['configFile'] = inputfile[:-2] + '_auto_config%s.json' % env['suffix']
        configFile = env['configFile']
        print "Generate configuration file..."
        step3GenerateConfigFileNormalWMM(env, out, configFile, logger)
        print "... done."
        # Generating instances
        if env['instances-limit'] == 0:
            print "Generating instances with no limit"
        else:
            print "Generating instances with limit %s" % env['instances-limit']
        dirname, filename = os.path.split(os.path.abspath(inputfile))
        swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
        listFile = swarmdirname + 'swarm_instances.list'
        step4GenerateInstances(env, cmdline, configFile, listFile)
        # Get file list
        return step5GetFileListNormal(listFile)


def callTranslatorSwarm(env, inputfile, logger=None):
    # setting up cmd
    starttime = time.time()

    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)

    if env['showcs']:   # Exit if this is the only job require to do
        # Extra feature, generating a configuration file for manual controlling context switch
        print "Now generating manual configuration file..."
        sys.stdout.flush()
        configFile = inputfile[:-2] + '_manual_config.json'
        configGen = utils.ConfigGenerator('', 2, 1, 100)
        configGen.generatingManualConfig(configFile)
        print "...done"
        sys.stdout.flush()
        logger.writelog()
        sys.exit(0)

    # set configuration file
    if env['configFile'] == '':
        # print "[Swarm by normal settings] Automatic creating configuration file..."
        if not env['automatic']:
            print 'Please set -A option if you want to automatically generate instances'
            sys.exit(2)
    env['configFile'] = inputfile[:-2] + '_auto_config%s.json' % env['suffix']
    configFile = env['configFile']

    # Generating instances
    if env['instances-limit'] == 0:
        print "Generating instances with no limit"
    else:
        print "Generating instances with limit %s" % env['instances-limit']
    dirname, filename = os.path.split(os.path.abspath(inputfile))
    swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
    listFile = swarmdirname + 'swarm_instances.list'
    step4GenerateInstances(env, cmdline, configFile, listFile)

    #print("It is \033[91mcallTranslatorSwarm in translator_handler.py\033[0m")
    # Get file list
    fileList, ok = step5GetFileListNormal(listFile)
    generateTime = time.time()
    print "generate instance time: %0.3f" % (generateTime - starttime)

    return fileList, ok

def callTranslatorSwarmSA(env, inputfile, logger=None):
    '''
    For SWARM translation + strategy for SAFE instances
    '''
    # setting up cmd
    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)
    # get thread line
    out, result = step2GetThreadLines(env, cmdline, inputfile)
    if not result:
        return out, result
    else:
        print "SEQUENTIAL ANALYSIS:"
        sys.stdout.flush()
        # Generating configuration file
        if env['configFile'] == '':
            env['configFile'] = inputfile[:-2] + '_auto_config%s.json' % env['suffix']

        configFile = env['configFile']
        step3GenerateConfigFileSA(env, out, configFile, logger)
        # Generating instances
        print "Generating %s instances..." % env['instances-limit']
        dirname, filename = os.path.split(os.path.abspath(inputfile))
        swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
        listFile = swarmdirname + "swarm_instances.list"
        step4GenerateInstances(env, cmdline, configFile, listFile)
        # get file list
        return step5GetFileListNormal(listFile)

'''
callTranslatorSwarmSub
# Execute context-bounded only
# generate configFile (schedulerNameList) and instances
# add by zy
'''
def callTranslatorSwarmSub(env, inputfile, logger=None):
    starttime = time.time()
    # setting up cmd
    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)

    if not env['contexts']:
        print("Please set --contexts option if you want to use context-bounded parallelization")
    elif env['contexts'] == 0:
        print("'contexts=0' is invalid for scheduler-parallel!")
    else:
        if env['configFile'] == '':
            # if not env['automatic']:
            #     print('Please set -A option if you want to automatically generate instances')
            #     sys.exit(2)
            dirname, filename = os.path.split(os.path.abspath(inputfile))
            #env['configFile'] = inputfile[:-2] + '_auto_config%s.json' % env['suffix']
            #貌似这块只保存了路径和空文件
            env['configFile'] = dirname + '/schedulingSeqConfig%s.json' % env['suffix']
            
        configFile = env['configFile']


    # Generating instances
    if env['instances-limit'] == 0:
        print ("Generating instances with no limit")
    else:
        print ("Generating instances with limit %s" % env['instances-limit'])
    dirname, filename = os.path.split(os.path.abspath(inputfile))
    swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
    #print("swarmdirname: %s\n" % swarmdirname)
    listFile = swarmdirname + 'swarm_instances.list'
    step4GenerateInstancesSub(env, cmdline, configFile, listFile)

    # print("It is \033[91mcallTranslatorSwarmSub in translator_handler.py\033[0m")
    # Get file list
    #fileList, ok = step5GetFileListNormal(listFile)
    generateTime = time.time()
    print ("generate instance time: %0.3f" % (generateTime - starttime))


    return step5GetFileListNormal(listFile)

'''
    callTranslatorSwarmFunc(env, inputfile, logger=None):
    context-bounded + function partioning
'''
def callTranslatorSwarmSubFunc(env, inputfile, logger=None):
    starttime = time.time()
    # setting up cmd
    cmdline = step1SetupCMD(env, inputfile, isSwarm=True, logger=logger)

    if not env['contexts']:
        print("Please set --contexts option if you want to use context-bounded parallelization")
    elif env['contexts'] == 0:
        print("'contexts=0' is invalid for scheduler-parallel!")
    else:
        # if env['configFile'] == '':
        #     # if not env['automatic']:
        #     #     print('Please set -A option if you want to automatically generate instances')
        #     #     sys.exit(2)
        #     dirname, filename = os.path.split(os.path.abspath(inputfile))
        #     env['configFile'] = dirname + '/schedulingSeqConfig%s.json' % env['suffix']
        dirname, filename = os.path.split(os.path.abspath(inputfile))   
        shcedulingConfigFile = dirname + '/schedulingSeqConfig%s.json' % env['suffix']
        partitionFuncConfigFile = inputfile[:-2] + '_auto_config%s.json' % env['suffix']


    # Generating instances
    if env['instances-limit'] == 0:
        print ("Generating instances with no limit")
    else:
        print ("Generating instances with limit %s" % env['instances-limit'])
    dirname, filename = os.path.split(os.path.abspath(inputfile))
    swarmdirname = dirname + '/' + filename[:-2] + '.swarm%s/' % env['suffix']
    
    listFile = swarmdirname + 'swarm_instances.list'
    step4GenerateInstancesSubFunc(env, cmdline, shcedulingConfigFile, partitionFuncConfigFile, listFile)

    # Get file list
    fileList, ok = step5GetFileListNormal(listFile)
    generateTime = time.time()
    print ("generate instance time: %0.3f" % (generateTime - starttime))

    return (fileList, ok)

