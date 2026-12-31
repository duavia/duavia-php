from ipaddress import IPv4Network, ip_network

from .db import Fault
from .shape import require


def network(value):
    require(isinstance(value, str) and "%" not in value, "invalid-allowed-ips")
    try:
        block = ip_network(value, strict=True)
    except ValueError:
        raise Fault(422, "invalid-allowed-ips") from None
    if "/" in value:
        require(value.partition("/")[2] == str(block.prefixlen), "invalid-allowed-ips")
    first = block.network_address
    if block.version == 6 and first.ipv4_mapped is not None:
        block = IPv4Network((first.ipv4_mapped, block.prefixlen - 96))
        first = block.network_address
    label = str(first) if block.prefixlen == block.max_prefixlen else str(block)
    return label, first.packed, block.broadcast_address.packed


def normalize(values):
    require(isinstance(values, list), "invalid-allowed-ips")
    return list(dict.fromkeys(network(value) for value in values))


def store(cur, scope, connection, networks):
    cur.execute("DELETE FROM ixl_connection_networks WHERE scope_id=%s AND connection_id=%s", (scope, connection))
    if networks:
        cur.executemany("""INSERT INTO ixl_connection_networks(scope_id,connection_id,network,first_ip,last_ip)
                           VALUES(%s,%s,%s,%s,%s)""", [(scope, connection, *item) for item in networks])


def attach(cur, scope, connections):
    if not connections:
        return
    grouped = {row["connection_id"]: [] for row in connections}
    cur.execute("""SELECT connection_id,network FROM ixl_connection_networks
                   WHERE scope_id=%s AND connection_id IN %s ORDER BY connection_id,network""", (scope, tuple(grouped)))
    for row in cur.fetchall():
        grouped[row["connection_id"]].append(row["network"])
    for row in connections:
        row["allowed_ips"] = grouped[row["connection_id"]]
