from functools import wraps
from flask import jsonify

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

