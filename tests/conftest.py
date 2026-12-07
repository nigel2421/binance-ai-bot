"""
Pytest configuration for binance ai bot tests.
Registers asyncio marker and provides async coroutine execution hook.
"""
import sys
from pathlib import Path
import pytest
import pytest_asyncio

# Ensure binance ai bot root is in sys.path
BOT_ROOT = Path(__file__).resolve().parent.parent
if str(BOT_ROOT) not in sys.path:
    sys.path.insert(0, str(BOT_ROOT))


def pytest_configure(config):
    config.addinivalue_line("markers", "asyncio: mark coroutine test to run via asyncio")


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    return pytest_asyncio.pytest_pyfunc_call(pyfuncitem)
