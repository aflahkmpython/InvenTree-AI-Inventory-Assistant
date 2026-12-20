"""Tests for access to the API with OAuth2 tokens, API tokens, and without authentication.

The scopes of an OAuth2 token limit what it may do, as in the API of InvenTree. They never extend the
permissions of its user.
"""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone

from oauth2_provider.models import AccessToken, Application
from rest_framework.test import APIClient

from users.models import ApiToken

from .base import PurchasingTestCase

BASE = "/plugin/ai-inventory-assistant/api/v1/"
READ = "g:read"
INVENTORY = "r:view:part r:view:stock"
PURCHASING = "r:view:purchase_order"
CSRF_TOKEN = "A" * 32


@override_settings(SITE_URL="http://testserver", CSRF_TRUSTED_ORIGINS=["http://testserver"])
class OAuth2Test(PurchasingTestCase):
    roles = ["part.view", "stock.view", "purchase_order.view"]

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.application = Application.objects.create(
            name="Inventory assistant test",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris="https://example.com/callback",
        )

    def setUp(self):
        super().setUp()
        self.supply("Acme", {1: "0.5"})
        self.run = self.post(BASE + "analysis-runs/", {}).data
        self.assertEqual(self.run["status"], "completed", self.run)
        self.client.logout()
        self.tokens = 0

    def token(self, scope, user=None, expires=timedelta(hours=1)):
        self.tokens += 1
        return AccessToken.objects.create(
            user=user or self.user,
            application=self.application,
            token=f"assistant-test-token-{self.tokens}",
            expires=timezone.now() + expires,
            scope=f"openid {scope}",
        ).token

    def request(self, method, url, token=None, data=None, header="Bearer"):
        """A request as a client which is not a browser makes it: CSRF checks are enforced."""
        if data is None and url.endswith("chat/"):
            data = {"messages": [{"role": "user", "content": "Hi"}]}
        client = APIClient(enforce_csrf_checks=True)
        client.cookies["csrftoken"] = CSRF_TOKEN
        headers = {"HTTP_X_CSRFTOKEN": CSRF_TOKEN}
        if token:
            headers["HTTP_AUTHORIZATION"] = f"{header} {token}"
        return client.generic(
            method, BASE + url, data=json.dumps(data or {}), content_type="application/json", **headers
        )

    def endpoints(self):
        """Each endpoint, with the scopes which it requires and the status of a successful request."""
        run = self.run["id"]
        return [
            ("GET", "status/", READ, 200),
            ("GET", "config/", READ, 200),
            ("GET", "analysis-runs/", INVENTORY, 200),
            ("GET", f"analysis-runs/{run}/", INVENTORY, 200),
            ("GET", f"analysis-runs/{run}/results/", INVENTORY, 200),
            ("GET", f"analysis-runs/{run}/purchasing-report/", f"{INVENTORY} {PURCHASING}", 200),
            ("GET", f"parts/{self.part.pk}/latest-result/", INVENTORY, 200),
            ("GET", "assistant/", INVENTORY, 200),
            # The assistant is off: the request was allowed, but cannot be answered
            ("POST", "assistant/chat/", INVENTORY, 409),
            ("POST", "analysis-runs/", INVENTORY, 201),
        ]

    def test_right_scopes(self):
        for method, url, scope, expected in self.endpoints():
            with self.subTest(method=method, url=url):
                response = self.request(method, url, self.token(scope))
                self.assertEqual(response.status_code, expected, response.content)

    def test_missing_scopes(self):
        for method, url, scope, _ in self.endpoints():
            # Each of the required scopes is needed
            for missing in scope.split():
                held = " ".join(other for other in scope.split() if other != missing) or "openid"
                with self.subTest(method=method, url=url, missing=missing):
                    response = self.request(method, url, self.token(held))
                    self.assertEqual(response.status_code, 403, response.content)

    def test_unrelated_scopes(self):
        token = self.token("r:view:build r:view:sales_order r:add:part r:change:stock")
        for method, url, _, _ in self.endpoints():
            with self.subTest(method=method, url=url):
                self.assertEqual(self.request(method, url, token).status_code, 403)

    def test_read_scope_does_not_start_runs(self):
        """The general read scope is not enough to start a run, or to read results."""
        before = self.run["id"]
        self.assertEqual(self.request("POST", "analysis-runs/", self.token(READ)).status_code, 403)
        self.assertEqual(self.request("GET", "analysis-runs/", self.token(READ)).status_code, 403)
        response = self.request("GET", "analysis-runs/", self.token(INVENTORY))
        self.assertEqual(response.data["results"][0]["id"], before)

    def test_suppliers_require_the_purchase_order_scope(self):
        url = f"analysis-runs/{self.run['id']}/results/"
        rows = self.request("GET", url, self.token(INVENTORY)).data["results"]
        self.assertIsNone(rows[0]["suggested_supplier_name"])
        self.assertIsNone(rows[0]["unit_price"])
        self.assertFalse(self.request("GET", "status/", self.token(READ)).data["can_view_suppliers"])
        self.assertEqual(
            self.request("GET", f"{url}?supplier=1", self.token(INVENTORY)).status_code, 403
        )

        token = self.token(f"{READ} {INVENTORY} {PURCHASING}")
        rows = self.request("GET", url, token).data["results"]
        self.assertEqual(rows[0]["suggested_supplier_name"], "Acme")
        self.assertTrue(self.request("GET", "status/", token).data["can_view_suppliers"])

    def test_scopes_do_not_extend_permissions(self):
        user = get_user_model().objects.create_user("limited", "limited@example.org", "password")
        token = self.token(f"{READ} {INVENTORY} {PURCHASING}", user=user)
        for method, url, _, _ in self.endpoints():
            if url in ("status/", "config/"):
                continue
            with self.subTest(method=method, url=url):
                self.assertEqual(self.request(method, url, token).status_code, 403)

    def test_purchasing_role_is_still_required(self):
        """A token with the purchase order scope, of a user without that role."""
        # Saved one by one, which updates the permissions of the group
        for rule_set in self.group.rule_sets.filter(name="purchase_order"):
            rule_set.can_view = False
            rule_set.save()
        token = self.token(f"{READ} {INVENTORY} {PURCHASING}")
        url = f"analysis-runs/{self.run['id']}/purchasing-report/"
        self.assertEqual(self.request("GET", url, token).status_code, 403)
        rows = self.request("GET", f"analysis-runs/{self.run['id']}/results/", token).data["results"]
        self.assertIsNone(rows[0]["suggested_supplier_name"])

    def test_invalid_tokens(self):
        scope = f"{READ} {INVENTORY} {PURCHASING}"
        for token in (self.token(scope, expires=timedelta(seconds=-1)), "not-a-token"):
            for method, url, _, _ in self.endpoints():
                with self.subTest(token=token, method=method, url=url):
                    self.assertEqual(self.request(method, url, token).status_code, 401)

    def test_anonymous(self):
        """The API, rather than InvenTree's own check of the login, authenticates these endpoints."""
        for method, url, _, _ in self.endpoints():
            with self.subTest(method=method, url=url):
                self.assertEqual(self.request(method, url).status_code, 401)
        self.assertEqual(self.request("GET", "status/").content, b'{"detail":"Authentication credentials were not provided."}')

    def test_api_token(self):
        """InvenTree's own API tokens are not limited by scopes. As in the API of InvenTree, they are
        sent as "Token": "Bearer" is for OAuth2 tokens."""
        key = ApiToken.objects.create(user=self.user, name="assistant-test").token
        for method, url, _, expected in self.endpoints():
            with self.subTest(method=method, url=url):
                response = self.request(method, url, key, header="Token")
                self.assertEqual(response.status_code, expected, response.content)
        self.assertEqual(self.request("GET", "status/", key, header="Bearer").status_code, 401)

    def test_session_requires_csrf(self):
        """A logged in browser must send the CSRF token with a request which changes data."""
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(BASE + "analysis-runs/", {}, format="json").status_code, 403)
        self.assertEqual(client.get(BASE + "analysis-runs/").status_code, 200)
