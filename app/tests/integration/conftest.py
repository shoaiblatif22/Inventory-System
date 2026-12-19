import os
import socket
import threading
import time
from uuid import uuid4

import pytest
import uvicorn
from psycopg import sql
from sqlalchemy.engine import make_url

from app.database.db import _runtime_engine
from app.tests.integration.database import connect, migrate, required_url

MODULES = ("catalogue", "stock")


@pytest.fixture
def cluster():
    return make_url(required_url("SCHEMA_TEST_DATABASE_URL", "a PostgreSQL admin URL"))


@pytest.fixture(scope="session")
def template_dbs():
    """One migrated database per module, created once and copied for each test."""
    url = make_url(required_url("SCHEMA_TEST_DATABASE_URL", "a PostgreSQL admin URL"))
    suffix = uuid4().hex
    urls = {module: url.set(database=f"{module}_template_{suffix}") for module in MODULES}
    with connect(url, autocommit=True) as admin:
        try:
            for module, template in urls.items():
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(template.database)))
                migrate(template, module)
            yield urls
        finally:
            for template in urls.values():
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(template.database),
                ))


@pytest.fixture
def migrated_dbs(cluster, template_dbs, monkeypatch):
    """A fresh copy of each migrated database, with the owner URLs in the environment."""
    suffix = uuid4().hex
    urls = {module: cluster.set(database=f"{module}_test_{suffix}") for module in MODULES}
    with connect(cluster, autocommit=True) as admin:
        created = []
        try:
            for module, url in urls.items():
                admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                    sql.Identifier(url.database), sql.Identifier(template_dbs[module].database),
                ))
                created.append(url)
                monkeypatch.setenv(
                    f"{module.upper()}_DATABASE_URL", url.render_as_string(hide_password=False),
                )
            yield urls
        finally:
            for url in created:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    sql.Identifier(url.database),
                ))


@pytest.fixture
def shop_api(migrated_dbs, monkeypatch):
    """Two shops and the API pointed at both databases as the inventory_api login."""
    shops = (uuid4(), uuid4())
    with connect(migrated_dbs["catalogue"]) as conn:
        for shop_id in shops:
            conn.execute("INSERT INTO organisations (id, name) VALUES (%s, 'Shop')", (shop_id,))
    rendered = []
    for module, url in migrated_dbs.items():
        api_url = url.set(username="inventory_api", password="local-app")
        rendered.append(api_url.render_as_string(hide_password=False))
        monkeypatch.setenv(f"{module.upper()}_DATABASE_URL", rendered[-1])
    monkeypatch.setenv("APP_ENV", "development")
    try:
        yield shops
    finally:
        for url in rendered:
            _runtime_engine(url).dispose()


@pytest.fixture
def server(shop_api, monkeypatch):
    """The app on a free local port, with the first test shop as the development shop."""
    from app.__main__ import app

    monkeypatch.setenv("DEV_ORGANISATION_ID", str(shop_api[0]))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    running.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def browser_context(server):
    """A Playwright browser context on the running app. Skipped without Playwright
    (`python -m playwright install chromium`); PLAYWRIGHT_CHROMIUM_PATH picks another Chromium."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_PATH") or None,
        )
        yield browser.new_context(base_url=server)
        browser.close()
