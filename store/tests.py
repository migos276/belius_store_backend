import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from . import serializers
from .models import Category, Order, Product, ShopSettings
from .whatsapp import clean_number, notify_order


class FakeCarey(BaseHTTPRequestHandler):
    code, received = 200, []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeCarey.received.append((self.path, self.headers["Authorization"], body))
        out = {"id": "x", "status": "queued"} if self.code == 200 else {"error": "number_not_connected", "detail": "Numéro déconnecté."}
        self.send_response(self.code)
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())

    def log_message(self, *a):
        pass


class WhatsappTests(TransactionTestCase):
    def setUp(self):
        FakeCarey.code, FakeCarey.received = 200, []
        self.srv = HTTPServer(("127.0.0.1", 0), FakeCarey)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        conf = override_settings(CAREY_API_URL=f"http://127.0.0.1:{self.srv.server_port}/v1", CAREY_API_KEY="rk_test_fake")
        conf.enable()
        self.addCleanup(conf.disable)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        # Envoi synchrone pendant les tests
        p = patch.object(serializers, "notify_order_async", notify_order)
        p.start()
        self.addCleanup(p.stop)
        cat = Category.objects.create(name="Casques")
        self.product = Product.objects.create(category=cat, name="Casque X", price=15000, stock=5)
        self.client = APIClient()
        self.admin = APIClient()
        self.admin.force_authenticate(get_user_model().objects.create_superuser("a", "a@a.cm", "x"))

    def order(self):
        return self.client.post("/api/orders/", {
            "full_name": "Jean *Mbarga*\nfaux", "phone": "690 00 00 00", "city": "Douala", "address": "Akwa",
            "payment_method": "momo", "lines": [{"product": self.product.pk, "quantity": 2}]}, format="json")

    def test_order_is_sent(self):
        r = self.order()
        self.assertEqual(r.status_code, 201)
        self.assertNotIn("whatsapp_status", r.data)
        path, auth, body = FakeCarey.received[0]
        self.assertEqual((path, auth, body["to"]), ("/v1/messages", "Bearer rk_test_fake", "237686310161"))
        for part in (r.data["reference"], "Jean Mbarga faux", "690 00 00 00", "Douala", "Akwa", "2 × Casque X — 30 000 FCFA",
                     "Total à payer : 32 000 FCFA", "Paiement à la livraison", "https://wa.me/237690000000"):
            self.assertIn(part, body["text"])
        self.assertEqual(Order.objects.get().whatsapp_status, "sent")

    def test_failure_keeps_order_and_can_resend(self):
        FakeCarey.code = 409
        self.assertEqual(self.order().status_code, 201)
        o = Order.objects.get()
        self.assertEqual((o.whatsapp_status, o.whatsapp_error), ("failed", "Numéro déconnecté."))
        FakeCarey.code = 200
        self.assertEqual(self.client.post(f"/api/orders/{o.pk}/notify/").status_code, 401)
        self.assertEqual(self.admin.post(f"/api/orders/{o.pk}/notify/").data["whatsapp_status"], "sent")

    def test_settings(self):
        self.assertEqual(self.client.get("/api/admin/settings/").status_code, 401)
        r = self.admin.get("/api/admin/settings/")
        self.assertEqual(r.data, {"whatsapp_number": "686310161", "whatsapp_enabled": True, "api_key_configured": True})
        self.assertEqual(self.admin.patch("/api/admin/settings/", {"whatsapp_number": "12"}, format="json").status_code, 400)
        self.admin.patch("/api/admin/settings/", {"whatsapp_number": "+237 677 00 00 00"}, format="json")
        self.assertEqual(ShopSettings.load().whatsapp_number, "677000000")
        self.order()
        self.assertEqual(FakeCarey.received[0][2]["to"], "237677000000")
        self.admin.patch("/api/admin/settings/", {"whatsapp_enabled": False}, format="json")
        self.order()
        self.assertEqual(len(FakeCarey.received), 1)
        self.assertEqual(Order.objects.first().whatsapp_status, "")

    def test_clean_number(self):
        self.assertEqual({clean_number(x) for x in ("686310161", "+237 686 31 01 61", "00237686310161")}, {"237686310161"})
