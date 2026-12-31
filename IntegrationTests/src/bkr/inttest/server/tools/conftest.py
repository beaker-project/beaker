import pytest


@pytest.fixture(autouse=True)
def rollback() -> None:
    """Keep the commits, the commands run in another process"""
