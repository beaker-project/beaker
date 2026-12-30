import pytest


@pytest.fixture(scope="package", autouse=True)
def beaker_selenium_suite():
    from bkr.inttest.server.selenium import setup_package, teardown_package

    setup_package()
    yield
    teardown_package()
