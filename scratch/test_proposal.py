import sys
import os
sys.path.insert(0, os.path.abspath("."))
import asyncio
import json
from src.api.deriv_client import DerivClient

async def run():
    c = DerivClient()
    await c.connect()
    payload_call = {
        "proposal": 1,
        "amount": 10,
        "basis": "stake",
        "contract_type": "CALL",
        "currency": "USD",
        "duration": 5,
        "duration_unit": "m",
        "symbol": "cryBTCUSD",
    }
    res_call = await c.request(payload_call)
    print("CALL with symbol:", json.dumps(res_call, indent=2))

    payload_call2 = dict(payload_call)
    del payload_call2["symbol"]
    payload_call2["underlying_symbol"] = "cryBTCUSD"
    res_call2 = await c.request(payload_call2)
    print("CALL with underlying_symbol:", json.dumps(res_call2, indent=2))

    await c.disconnect()

if __name__ == "__main__":
    asyncio.run(run())
