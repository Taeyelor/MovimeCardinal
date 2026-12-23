import json
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from ...telegram import NoRedirect
from .tron_keys import address_from_private_key, sign_digest


class TronWalletError(RuntimeError):
    pass


def _validate_base(base):
    url = urlsplit(base)
    if (not url.hostname or url.username or url.password or url.fragment or url.query
            or (url.scheme != "https" and not
                (url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}))):
        raise ValueError("TRON node requires HTTPS or loopback HTTP.")
    return base.rstrip("/")


class TronWallet:
    def __init__(self, base, api_key=None):
        self.base = _validate_base(base)
        self.api_key = api_key
        self.opener = build_opener(NoRedirect())

    def _call(self, path, payload):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["TRON-PRO-API-KEY"] = self.api_key
        request = Request(f"{self.base}{path}", json.dumps(payload).encode(), headers)
        try:
            with self.opener.open(request, timeout=12) as response:
                return json.load(response)
        except (OSError, ValueError) as error:
            raise TronWalletError("TRON node did not answer.") from error

    def balance(self, address):
        result = self._call("/wallet/getaccount", {"address": address, "visible": True})
        if not isinstance(result, dict):
            raise TronWalletError("TRON node returned an unreadable account.")
        if "Error" in result:
            raise TronWalletError(str(result["Error"]))
        balance = result.get("balance", 0)
        if type(balance) is not int or balance < 0:
            raise TronWalletError("TRON node returned an invalid balance.")
        return balance

    def transfer(self, private_key, destination, amount_sun):
        owner = address_from_private_key(private_key)
        unsigned = self._call("/wallet/createtransaction", {
            "owner_address": owner, "to_address": destination, "amount": int(amount_sun), "visible": True,
        })
        if not isinstance(unsigned, dict) or "txID" not in unsigned:
            raise TronWalletError(str(unsigned.get("Error") if isinstance(unsigned, dict) else "TRON node refused the transfer."))
        try:
            digest = bytes.fromhex(unsigned["txID"])
        except (ValueError, TypeError) as error:
            raise TronWalletError("TRON node returned an invalid transaction.") from error
        if len(digest) != 32:
            raise TronWalletError("TRON node returned an invalid transaction.")
        unsigned["signature"] = [sign_digest(private_key, digest).hex()]
        receipt = self._call("/wallet/broadcasttransaction", unsigned)
        if not isinstance(receipt, dict) or receipt.get("result") is not True:
            message = receipt.get("message") if isinstance(receipt, dict) else None
            if isinstance(message, str):
                try:
                    message = bytes.fromhex(message).decode("utf-8", "replace")
                except ValueError:
                    pass
            raise TronWalletError(message or "TRON node rejected the transfer.")
        return receipt.get("txid") or unsigned["txID"]
