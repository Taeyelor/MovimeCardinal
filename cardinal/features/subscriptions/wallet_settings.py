import re
from dataclasses import dataclass

from psycopg.rows import dict_row

from .providers import TronChain
from .tron_wallet import TronWallet, _validate_base
from .trx_orders import validate_address
from .wallet_crypto import decrypt, encrypt, wallet_secret


HASH = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True)
class WalletConfig:
    master_address: str | None
    master_key: str | None
    chain_url: str | None
    chain_api_key: str | None
    genesis_hash: str | None
    start_height: int | None
    auto_sweep: bool
    sweep_threshold_sun: int
    fee_reserve_sun: int

    @property
    def configured(self):
        return bool(self.master_address and self.master_key and self.chain_url
                    and self.genesis_hash and self.start_height is not None)

    @property
    def chain_configured(self):
        return bool(self.chain_url and self.genesis_hash and self.start_height is not None)


def _row(db):
    return db.cursor(row_factory=dict_row).execute(
        "SELECT * FROM trx_wallet_settings WHERE singleton").fetchone()


def configured(db):
    row = _row(db)
    return bool(row and row["master_address"] and row["master_key_encrypted"]
                and row["chain_url"] and row["genesis_hash"] and row["start_height"] is not None)


def load(db, *, with_key=False):
    row = _row(db)
    if row is None:
        raise ValueError("Wallet settings are missing.")
    master_key = None
    if with_key and row["master_key_encrypted"]:
        master_key = decrypt(wallet_secret(), row["master_key_encrypted"])
    return WalletConfig(
        master_address=row["master_address"],
        master_key=master_key,
        chain_url=row["chain_url"],
        chain_api_key=row["chain_api_key"],
        genesis_hash=row["genesis_hash"],
        start_height=row["start_height"],
        auto_sweep=row["auto_sweep"],
        sweep_threshold_sun=row["sweep_threshold_sun"],
        fee_reserve_sun=row["fee_reserve_sun"],
    )


def _parse_int(raw, label, *, minimum=0):
    value = str(raw).strip()
    if not re.fullmatch("[0-9]+", value):
        raise ValueError(f"{label} باید عدد صحیح نامنفی باشد.")
    number = int(value)
    if number < minimum:
        raise ValueError(f"{label} باید عدد صحیح نامنفی باشد.")
    return number


def save(db, form):
    master_address = form.get("master_address", "").strip()
    if master_address:
        validate_address(master_address)
    chain_url = form.get("chain_url", "").strip()
    if chain_url:
        _validate_base(chain_url)
    genesis_hash = form.get("genesis_hash", "").strip().lower()
    if genesis_hash and not HASH.fullmatch(genesis_hash):
        raise ValueError("هش بلوک آغازین باید ۶۴ رقم هگز باشد.")
    start_raw = form.get("start_height", "").strip()
    start_height = _parse_int(start_raw, "ارتفاع شروع") if start_raw else None
    sweep_threshold = _parse_int(form.get("sweep_threshold_sun", "0"), "آستانهٔ انتقال خودکار")
    fee_reserve = _parse_int(form.get("fee_reserve_sun", "0"), "ذخیرهٔ کارمزد")
    auto_sweep = form.get("auto_sweep") == "yes"
    private_key = form.get("master_private_key", "").strip()
    if private_key and not HASH.fullmatch(private_key.lower()):
        raise ValueError("کلید خصوصی باید ۶۴ رقم هگز باشد.")
    encrypted = encrypt(wallet_secret(), private_key.lower()) if private_key else None
    db.execute("""
        UPDATE trx_wallet_settings SET
            master_address=%s,
            master_key_encrypted=coalesce(%s, master_key_encrypted),
            chain_url=%s, chain_api_key=%s, genesis_hash=%s, start_height=%s,
            auto_sweep=%s, sweep_threshold_sun=%s, fee_reserve_sun=%s,
            updated_at=clock_timestamp()
        WHERE singleton
    """, (master_address or None, encrypted, chain_url or None,
          form.get("chain_api_key", "").strip() or None, genesis_hash or None,
          start_height, auto_sweep, sweep_threshold, fee_reserve))
    if master_address:
        db.execute("""
            INSERT INTO trx_wallets (address, role) VALUES (%s, 'master')
            ON CONFLICT (address) DO UPDATE SET role='master'
        """, (master_address,))
    return True


def chain(config):
    return TronChain(config.chain_url, config.genesis_hash, config.chain_api_key)


def wallet(config):
    return TronWallet(config.chain_url, config.chain_api_key)
