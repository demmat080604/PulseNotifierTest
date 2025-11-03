from __future__ import annotations
from web3 import Web3
from app.core.settings import settings

w3 = Web3(Web3.HTTPProvider(settings.rpc_url))
