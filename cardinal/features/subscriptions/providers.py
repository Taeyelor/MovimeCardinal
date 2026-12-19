import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from ...telegram import NoRedirect
from .trx_chain import HASH, read_block
from .trx_orders import validate_address


def sales_integrations_configured():
    return all(os.environ.get(key) for key in (
        "CARDINAL_TRX_CHAIN_URL", "CARDINAL_TRX_GENESIS_HASH", "CARDINAL_TRX_START_HEIGHT",
        "CARDINAL_TRX_WALLET_URL", "CARDINAL_TRX_WALLET_TOKEN",
    ))


class TronChain:
    def __init__(self, base, genesis_hash, api_key=None):
        url = urlsplit(base)
        if (not url.hostname or url.username or url.password or url.fragment or url.query
                or (url.scheme != "https" and not
                    (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}))):
            raise ValueError("TRON data service requires HTTPS or loopback HTTP.")
        if not HASH.fullmatch(genesis_hash):
            raise ValueError("Set the expected TRON genesis block ID.")
        self.base = base.rstrip("/")
        self.genesis_hash = genesis_hash
        self.api_key = api_key
        self.opener = build_opener(NoRedirect())

    @classmethod
    def from_env(cls):
        return cls(os.environ["CARDINAL_TRX_CHAIN_URL"], os.environ["CARDINAL_TRX_GENESIS_HASH"],
                   os.environ.get("CARDINAL_TRX_CHAIN_KEY"))

    def call(self, method, payload):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["TRON-PRO-API-KEY"] = self.api_key
        request = Request(f"{self.base}/walletsolidity/{method}", json.dumps(payload).encode(), headers)
        with self.opener.open(request, timeout=12) as response:
            return json.load(response)

    def tip(self):
        return read_block(self.call("getnowblock", {}))[0]

    def block(self, height):
        block = self.call("getblockbynum", {"num": height})
        if read_block(block)[0] != height:
            raise ValueError("Finalized block height did not match request.")
        return block

    def check_network(self):
        if read_block(self.block(0))[1] != self.genesis_hash:
            raise ValueError("TRON provider returned the wrong genesis block.")


def wallet_address(order_id):
    url = os.environ["CARDINAL_TRX_WALLET_URL"]
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.query
            or (parsed.scheme != "https" and not
                (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}))):
        raise ValueError("Wallet service requires HTTPS or loopback HTTP.")
    key = f"cardinal-order-{order_id}"
    request = Request(url, json.dumps({"reference": key}).encode(),
                      {"Content-Type": "application/json", "Idempotency-Key": key,
                       "Authorization": f"Bearer {os.environ['CARDINAL_TRX_WALLET_TOKEN']}"})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        return validate_address(json.load(response)["address"])
