# -*- coding: utf-8 -*-

# This code is part of the TrinityX software suite
# Copyright (C) 2023  ClusterVision Solutions b.v.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>

"""
This file will create the settings.
"""

__author__ = "Diego Sonaglia"
__copyright__ = "Copyright 2022, Luna2 Project[OOD]"
__license__ = "GPL"
__version__ = "2.0"
__maintainer__ = "ClusterVision Solutions Development Team"
__email__ = "support@clustervision.com"
__status__ = "Development"

import os
import toml


INFINIBAND_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "settings", "app.toml")
MANAGER_NAME = "TrinityX"
MANAGER_NAME_OOD = "TrinityX-OOD"
MANAGED_PROPERTIES = ["Boards", "SocketsPerBoard", "CoresPerSocket", "ThreadsPerCore", "RealMemory", "TmpDisk", "CpuBind", "Gres", "State"]

def get_app_configs():
    """
    This method will read the configuration file and return the settings.
    """
    config = toml.load(INFINIBAND_CONFIG_PATH)
    return config

def get_env_configs():
    config = {}
    for key, value in os.environ.items():
        if key.startswith("OOD_"):
            config[key[5:]] = value
    return config

def get_configs():
    """
    This method will read the configuration file and return the settings.
    """
    configs = {
        "APP": get_app_configs(),
        "ENV": get_env_configs()
    }
    return configs

def get_slurm_files():
    """
    This method will return the the file names for slurm configs.
    """
    configs = {
        'nodes': '/etc/slurm/slurm-nodes.conf',
        'partitions': '/etc/slurm/slurm-partitions.conf',
        'gres': '/etc/slurm/gres.conf'}
    return configs

def get_slurm_backup_files():
    """
    This method will return the the file names for slurm configs backups.
    """
    configs = {
        'nodes': '/etc/slurm/slurm-nodes.conf.bkp',
        'partitions': '/etc/slurm/slurm-partitions.conf.bkp',
        'gres': '/etc/slurm/gres.conf.bkp'}
    return configs
