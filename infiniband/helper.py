#!/usr/bin/env python3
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
Helper Class for the Infiniband Application.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2025, TrinityX[AlertX]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"


from constant import DRAIN_REASON


def slurm_states(nodes: list) -> list:
    """
    Each node as the page colours it: down, idle, or drain with its reason, from the
    Slurm state flags trixd reads.
    """
    response = []
    for node in nodes:
        states = [s.lower() for s in node["state"]]
        if any(x in states for x in ["down", "unknown", "not_responding"]):
            response.append({"name": node["name"], "state": "down"})
        elif any(x in states for x in ["drain"]):
            if DRAIN_REASON in node["reason"]:
                response.append({"name": node["name"], "state": "drain", "reason": DRAIN_REASON})
            else:
                response.append({"name": node["name"], "state": "drain", "reason": node["reason"]})
        elif any(x in states for x in ["idle", "busy", "mixed", "allocated"]):
            response.append({"name": node["name"], "state": "idle"})
    return response

