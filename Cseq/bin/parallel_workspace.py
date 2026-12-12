# -*- coding: utf-8 -*-
"""
NIChecker parallel sequential-generation workspace helpers.

When translator_handler runs multiple generator workers, each worker sets:
  NICHECKER_PARALLEL_TASK_ID
  NICHECKER_PARALLEL_WORKSPACE  (absolute directory for this task's artifacts)

CSeq front-ends redirect swarm outputs and selected artifacts into that workspace.
Unset env vars => legacy single-process behaviour (paths unchanged).
"""
import os

ENV_WORKSPACE = 'NICHECKER_PARALLEL_WORKSPACE'
ENV_TASK_ID = 'NICHECKER_PARALLEL_TASK_ID'


def get_parallel_workspace():
    return os.environ.get(ENV_WORKSPACE, '').strip()


def get_parallel_task_id():
    return os.environ.get(ENV_TASK_ID, '').strip()


def artifact_path(filename):
    """
    Place file under the parallel workspace when set; otherwise use relative name as before.
    Ensures parent directory exists when using workspace.
    """
    ws = get_parallel_workspace()
    if ws:
        ws = os.path.abspath(ws)
        if not os.path.isdir(ws):
            try:
                os.makedirs(ws)
            except OSError:
                pass
        return os.path.join(ws, filename)
    return filename


def tile_selection_dir(base_tile_dir_alternative):
    """
    tileSelectionConfig directory: under workspace when parallel, else next to input (original).
    """
    ws = get_parallel_workspace()
    if ws:
        d = os.path.join(os.path.abspath(ws), 'tileSelectionConfig')
        if not os.path.isdir(d):
            try:
                os.makedirs(d)
            except OSError:
                pass
        return d
    if not os.path.isdir(base_tile_dir_alternative):
        try:
            os.makedirs(base_tile_dir_alternative)
        except OSError:
            pass
    return base_tile_dir_alternative
