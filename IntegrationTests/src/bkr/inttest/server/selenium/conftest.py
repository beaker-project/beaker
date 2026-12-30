import pytest


@pytest.fixture(scope="package", autouse=True)
def beaker_selenium_suite():
    from bkr.inttest.server.selenium import teardown_package

    yield
    teardown_package()
