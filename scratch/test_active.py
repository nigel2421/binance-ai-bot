import sys
import os
sys.path.insert(0, os.path.abspath("."))
import asyncio
import json
from src.api.deriv_client import DerivClient

async def run():
    c = DerivClient()
    await c.connect()
    res = await c.request({'active_symbols': 'brief'})
    print("KEYS IN RESPONSE:", res.keys())
    active_syms = res.get('active_symbols', [])
    print("COUNT OF ACTIVE SYMBOLS:", len(active_syms))
    crypto_syms = [s for s in active_syms if 'crypto' in str(s.get('market','')).lower() or 'crypto' in str(s.get('submarket','')).lower()]
    print("CRYPTO SYMBOLS COUNT:", len(crypto_syms))
    if crypto_syms:
        print("SAMPLE CRYPTO ITEM:", json.dumps(crypto_syms[0], indent=2))
    await c.disconnect()

if __name__ == "__main__":
    asyncio.run(run())
