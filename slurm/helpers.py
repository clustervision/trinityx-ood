from functools import wraps
from flask import jsonify

from trinityx_config_manager.parsers.ood_slurm_partitions import (
    OODSlurmPartitionsConfigParser,
)
from trinityx_config_manager.parsers.ood_slurm_nodes import (
    OODSlurmNodesConfigParser,
)

import trixd_client


def get_luna_nodes():
    """
    Luna's nodes, through trixd's forward to Luna: this tile talks to trixd only.
    """
    response = trixd_client.Trixd().call("GET", "luna/config/node")
    if response.status_code != 200:
        raise trixd_client.Declined(
            f"Error {response.status_code} fetching luna nodes: {response.text}",
            response.status_code,
        )
    return response.json()


def managed_by_ood():
    """Check if the configuration files are managed by OOD."""
    partitions_parser = OODSlurmPartitionsConfigParser().read()
    nodes_parser = OODSlurmNodesConfigParser().read()
    # print(
    #     f"checking if partitions is managed by OOD: {partitions_parser.get_manager()}",
    #     file=sys.stderr,
    # )
    # print(
    #     f"checking if nodes is managed by OOD: {nodes_parser.get_manager()}",
    #     file=sys.stderr,
    # )
    return partitions_parser.is_manager() and nodes_parser.is_manager()
