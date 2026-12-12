""" CSeq Program Analysis Framework
    configuration file

"""

# directory where to save debug files, cannot be empty, do not use trailing /
debugpath = 'log'

# default analysis
defaultchain = 'lazy'

# 23.11.3 add parallel
# 24.10.10 revised context-bounded (subScheduler) + function partitioning
defaultswarmchain = 'swarm_parallel'

# 24.10.10 add parallel for context-bounded only (subScheduler)
defaultcontextchain = 'parallel_sub_only'

