import json
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from ...telegram import NoRedirect
from .trx_chain import HASH, read_block

MIN_CALL_INTERVAL = 0.5


def sales_integrations_configured(db):
    row = db.execute("""
        SELECT master_address, master_key_encrypted, chain_url, genesis_hash, start_height
        FROM trx_wallet_settings WHERE singleton
    """).fetchone()
    return bool(row and row[0] and row[1] and row[2] and row[3] and row[4] is not None)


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
        self._last_call = 0.0

    def _open(self, request):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["TRON-PRO-API-KEY"] = self.api_key
        for name, value in headers.items():
            request.add_header(name, value)
        wait = MIN_CALL_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        with self.opener.open(request, timeout=12) as response:
            return json.load(response)

    def call(self, method, payload):
        request = Request(f"{self.base}/walletsolidity/{method}", json.dumps(payload).encode())
        return self._open(request)

    def tip(self):
        return self.head()[0]

    def head(self):
        return read_block(self.call("getnowblock", {}))

    def account_transactions(self, address, min_timestamp, fingerprint=None):
        query = {"only_confirmed": "true", "limit": "200", "order_by": "block_timestamp,asc",
                 "min_timestamp": str(min_timestamp)}
        if fingerprint:
            query["fingerprint"] = fingerprint
        path = f"{self.base}/v1/accounts/{address}/transactions?{urlencode(query)}"
        return self._open(Request(path))

    def block(self, height):
        block = self.call("getblockbynum", {"num": height})
        if read_block(block)[0] != height:
            raise ValueError("Finalized block height did not match request.")
        return block

    def check_network(self):
        if read_block(self.block(0))[1] != self.genesis_hash:
            raise ValueError("TRON provider returned the wrong genesis block.")
