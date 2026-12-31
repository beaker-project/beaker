import pytest


@pytest.fixture(scope="package", autouse=True)
def beaker_selenium_suite():
    from bkr.inttest.server.selenium import teardown_package

    yield
    teardown_package()


@pytest.fixture(autouse=True)
def rollback() -> None:
    """Keep the commits, the browser sends requests while the test uses the database"""
