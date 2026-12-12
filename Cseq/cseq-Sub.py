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


def _log_ssr_metric(cseqenv, stage, tsche='NA', rsche='NA', ttile='NA', rtile='NA'):
    mode_info = _load_mode_info_safe()
    program_name = os.path.basename(os.path.dirname(os.path.abspath(cseqenv.inputfile)))
    print("SSR_METRIC program=%s var=%s pattern=%s stage=%s TSche=%s RSche=%s TTile=%s RTile=%s origin=%s" % (
        program_name, mode_info['var'], mode_info['pattern'], stage, tsche, rsche, ttile, rtile, _origin_tag()))


def _log_artifact_write(target_path, func_name, branch_name):
    print("[artifact-write] origin=%s func=%s branch=%s cwd=%s workspace=%s path=%s" % (
        _origin_tag(), func_name, branch_name, os.getcwd(), _npw.get_parallel_workspace(),
        os.path.abspath(target_path)))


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
    configFile = ''
    schedulingConfigFile = ''   # 24.10.08 add scheduling config file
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

    contexts = 0
    cores = 0
    schedulerList = []
    reducedSchedulingDic ={}
    isCaptureThreadName = False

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
        	core.utils.colors.HIGHLIGHT, core.config.defaultcontextchain, core.utils.colors.NO)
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
        print "   -C, --config-swarm<X>      configuration file for swarm translation"
        print "   -Z, --list-instance<X>     list of instances"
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
    # print("use loopAbs:%s use slice:%s use labelReduc:%s" % (cseqenv.loopAbs, cseqenv.proSlice, cseqenv.labelReduc))

    # Extract the configuration from the command-line or set it to the default.
    cseqenv.chainname = core.utils.extractparamvalue(cseqenv.cmdline, '-l','--load', core.config.defaultcontextchain)
    cseqenv.chainfile = os.path.join(
        CSEQ_ROOT, 'modules', '%s.chain' % core.utils.extractparamvalue(cseqenv.cmdline, '-l', '--load', core.config.defaultcontextchain)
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
        shortargs = "hHdi:o:I:e:DSMvl:LC:YZ:"
        longargs = [ "help", "detailedhelp", "detail", "input=", "output=", "include=",
                     "error-label=",
                     "debug", "symbols", "modules", "version",
                     "load=", "list-chains",
                     "config-swarm-context-bounded=", "contextswitch", "list-instance=", "suffix=", "dump-env",
                     "contexts=", "cores="
                     ]    # <-- append module params here

        # add one command-line parameter for each module-specific parameter
        for p in cseqenv.params:
            longargs.append("%s%s" % (p.id, '' if p.isflag() else '='))
        # print(longargs)

        cseqenv.opts, cseqenv.args = getopt.getopt(sys.argv[1:], shortargs, longargs)

    except getopt.GetoptError, err:
        usage(cseqenv.cmdline[0], 'error: ' +str(err))

    for o, a in cseqenv.opts:
        if   o in ("-v", "--version")       : print FRAMEWORK_VERSION; return
        elif o in ("-h", "--help")          : usage(cseqenv.cmdline[0],'')
        elif o in ("-H", "--detailedhelp")  : usage(cseqenv.cmdline[0],'',detail=True)
        elif o in ("-l", "--load")          : pass # handled beforehand, see above
        elif o in ("-L", "--list-modules")  : print listmodulechains(); sys.exit(0)
        elif o in ("-D", "--debug")         : cseqenv.debug = True
        elif o in ("-S", "--showsymbols")   : cseqenv.showsymbols = True
        elif o in ("-d", "--detail")        : detail = True
        elif o in ("-i", "--input")         : cseqenv.inputfile = a
        elif o in ("-o", "--output")        : cseqenv.outputfile = a
        elif o in ("-I", "--include")       : cseqenv.includepath = a
        elif o in ("-C", "--config-swarm-context-bounded")  : cseqenv.schedulingConfigFile = a
        elif o in ("-Y", "--contextswitch") : cseqenv.contextswitch = True
        elif o in ("-Z", "--list-instance") : cseqenv.listfile = a
        elif o in ("--suffix", ) : suffix = a
        elif o in ("--dump-env", ) : dumpEnv = True
        elif o in ("--contexts",): cseqenv.contexts = int(a)
        elif o in ("--cores",): cseqenv.cores= int(a)
        else: # module-specific parameters
            cseqenv.paramvalues[o[2:]] = a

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

    dirname, filename = os.path.split(os.path.abspath(cseqenv.inputfile))
    if _npw.get_parallel_workspace():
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

    # 检查并删除已存在的配置文件（并行生成子任务不删源目录共享文件）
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

            if m.getname() == "lazyseq_sub" and cseqenv.configFile != '':
                cseqenv.contextswitch = True

            m.initparams(cseqenv)
            m.loadfromstring(output, cseqenv)
            output = m.output


            if m.name() in ['inliner', 'slice', 'LoopAbstraction', 'insertLabel']:
                # print(output)
                pass

            if m.name() in ['slice'] and cseqenv.proSlice:
                #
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

                #
                for func in m.funcdict:
                    isr = func  # func[:func.rfind('_')]
                    if isr in isrdict:
                        data[func] = isrdict[isr].getPrio()
                data['main_task'] = 0  # 'main_task_0'

                # print(isrdict)
                # print(m.funcdict)
                # print(data)

                import json
                with open(_npw.artifact_path('data.json'), 'w') as f:
                    json.dump(data, f)
                _log_artifact_write(_npw.artifact_path('data.json'), 'main', 'slice_data_json')

                # call jar
                import subprocess
                cmd2 = ["java", "-jar", _jar_file("testSlice.jar"), fileName]
                # print(cmd2)
                try:
                    output2 = subprocess.check_output(cmd2, stderr=subprocess.STDOUT)
                # print(output2)
                except subprocess.CalledProcessError as e:
                    print("java program err %s", e.output)
                    exit()

                #
                output = m.codeWithoutFuncdef
                labelFile = _ws_filepathprefix(cseqenv.inputfile, 'slice_seq_istLab_')
                src = open(labelFile, "r")
                lines = (src.read()).split('\n')
                q = 0
                while q < len(lines):
                    output += lines[q]
                    output += '\n'
                    q += 1
                # print(output)
                # name = core.utils.filepathprefix(cseqenv.inputfile,'lazy_')
                # core.utils.saveFile(name,output)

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

                    # print(m.funcdict)
                    # print(data)

                    import json
                    with open(_npw.artifact_path('data.json'), 'w') as f:
                        json.dump(data, f)
                    _log_artifact_write(_npw.artifact_path('data.json'), 'main', 'insertLabel_data_json')

                    import subprocess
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
                    # print(output)
                    insertLabelOutput = output
                    pass

            if m.getname() == "lazyseq_sub" and cseqenv.schedulingConfigFile != '':
                cseqenv.contextswitch = False
                # generate SchedulerNameDic
                schedulingConfigGen = bin.genSchedulerDic.genSchedulerDic()
                _log_artifact_write(cseqenv.schedulingConfigFile, 'main', 'generateSchedulerNameDic_target')
                schedulingConfigGen.generateSchedulerNameDic(cseqenv.schedulingConfigFile, cseqenv.contexts, m.threadNameList)
                cseqenv.schedulerListDic = schedulingConfigGen.schedulerNameDic
                cseqenv.metric_tsche = len(cseqenv.schedulerListDic)
                _log_ssr_metric(cseqenv, 'schedule_generated', tsche=cseqenv.metric_tsche)

                output = insertLabelOutput
                pass


            if m.name() in ['SequenceReduction'] and cseqenv.SchedulingSR:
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

                import json
                with open(_npw.artifact_path('data.json'), 'w') as f:
                    json.dump(data, f)
                _log_artifact_write(_npw.artifact_path('data.json'), 'main', 'SSR_data_json')
 
                # 构建命令
                command = [
                    'java', '-jar', _jar_file('testPatternAnalysis.jar'),
                    fileName,
                    _npw.artifact_path('data.json'),
                    config_json_path
                ]
                import subprocess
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
                                _log_artifact_write(output_file_path, 'main', 'SSR_reduced_config')
                            except ValueError as e:
                                print("Failed to decode JSON:", e)

                            # 将运行时间写入另一个文件
                            try:
                                with open(output_runtime_path, 'w') as runtime_file:
                                    runtime_file.write(runtime_str + " ms")
                                _log_artifact_write(output_runtime_path, 'main', 'SSR_runtime')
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
                    'mode_summary',
                    tsche=getattr(cseqenv, 'metric_tsche', 'NA'),
                    rsche=cseqenv.metric_rsche,
                    ttile=0,
                    rtile=0
                )
                              
                pass
          

            if 'inputtooutput' in dir(m) and m.getname() and m.getname() != 'lazyseq_sub':   # linemapping only works on Translator (C-to-C) modules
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
    # print(output)

    # Swarm Generator
    if cseqenv.contextswitch:
        # Run all modules in a sequence
        # print("run after modules")
        # this branch will exit in lazyseq-parallel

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
                # print(output)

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
        # print "configFile: " + cseqenv.configFile
        # print("use loopAbs:%s use slice:%s use labelReduc:%s" % (cseqenv.loopAbs, cseqenv.proSlice, cseqenv.labelReduc))

        schedulingConfig = core.utils.parseConfig(cseqenv.schedulingConfigFile)
        # print(config)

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

        # parallel generate instance
        starttime = time.time()
        seqFileList = []
        pool_size = 4
        pool = multiprocessing.Pool(processes=pool_size)
        if cseqenv.schedulingConfigFile != '':
            if len(schedulingConfig) == 0:
                print("No atomicity violations were detected under the current context configuration")
                sys.exit(0)  # 或者使用 exit() 退出程序
        # Context-bounded only
        
        for i, c in enumerate(schedulingConfig):
            listfile = cseqenv.listfile + '.part%s' % i
            seqFileList.append(listfile)
            # generateSub(cseqenv, schedulingConfig, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile)
            pool.apply(generateSub, args=(cseqenv, schedulingConfig, c, i, seqfile, cachedOutput, cachedparams, dumpEnv, listfile))

        pool.close()
        pool.join()
        print 'in parallel with %s generators' % pool_size
        endtime = time.time()
        print "time: %0.3f" % (endtime - starttime)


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
    # print(localEnv.intervals)
    swarmseqfile = seqfile[:-2] + '__instance_%s_%s.c' % (i, c)
    temporaryfile = NamedTemporaryFile()
    # print swarmseqfile

    # Set environment for pre-module if applicable
    for item in localEnv.savecommand:
        if localEnv.savecommand[item] == 'tempfile':
            localEnv.paramvalues[item] = temporaryfile.name
        else:
            localEnv.paramvalues[item] = localEnv.savecommand[item]

    localEnv.outputfile = swarmseqfile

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

    with open(listfile, "w") as fout:
        fout.write('%s\n' % swarmseqfile)
    _log_artifact_write(listfile, 'generate', 'instance_list_part')
    core.utils.saveFile(swarmseqfile, output)
    _log_artifact_write(swarmseqfile, 'generate', 'instance_c')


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
    print("\033[92mHello! This is generateSub in cseq-subScheduler.py\033[0m")
    localEnv.outputfile = swarmseqfile
    #print("localEnv.outputfile")
    #print(localEnv.outputfile)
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
        print("localEnv.loadcommand")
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

    with open(listfile, "w") as fout:
        fout.write('%s\n' % swarmseqfile)
    _log_artifact_write(listfile, 'generateSub', 'instance_list_part')
    core.utils.saveFile(swarmseqfile, output)
    _log_artifact_write(swarmseqfile, 'generateSub', 'instance_c')
    # print("output %s" % output)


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



if __name__ == "__main__":
    main()

