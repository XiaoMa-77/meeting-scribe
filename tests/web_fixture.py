"""Loopback-only browser test server. Never use this fake engine in deployment."""

from meeting_scribe.web import Settings, create_app
from tests.test_web import FakeEngine

app = create_app(Settings(), FakeEngine())
