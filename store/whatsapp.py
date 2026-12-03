"""Notifications de commande par WhatsApp (API Carey, https://carey.tfs237.com/docs)."""
import json
import logging
import re
import threading
from urllib import error, request

from django.conf import settings
from django.db import connection

from .models import Order, ShopSettings

log = logging.getLogger(__name__)


class WhatsappError(Exception):
    pass


def clean_number(value):
    """« +237 686 31 01 61 » ou « 686310161 » -> « 237686310161 »."""
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("00"):
        digits = digits[2:]
    return f"237{digits}" if len(digits) == 9 else digits


def send_text(to, text):
    if not settings.CAREY_API_KEY:
        raise WhatsappError("Clé API absente : renseignez CAREY_API_KEY dans backend/.env.")
    req = request.Request(
        f"{settings.CAREY_API_URL}/messages",
        data=json.dumps({"to": clean_number(to), "text": text}).encode(),
        headers={
            "Authorization": f"Bearer {settings.CAREY_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "python-client/1.0",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=20) as res:
            data = json.load(res)
    except error.HTTPError as e:
        try:
            body = json.load(e)
            detail = body.get("detail") or body.get("error")
        except (ValueError, AttributeError):
            detail = None
        raise WhatsappError(str(detail or f"Erreur {e.code} de l'API WhatsApp.")) from e
    except (OSError, ValueError) as e:
        raise WhatsappError("Service WhatsApp injoignable.") from e
    if data.get("status") == "failed":
        raise WhatsappError(str(data.get("error") or "Échec de l'envoi."))
    return data


def money(v):
    return f"{int(v):,}".replace(",", " ") + " FCFA"


def one_line(v):
    """Texte saisi par le client : une ligne, sans caractères de mise en forme WhatsApp."""
    return re.sub(r"\s+", " ", re.sub(r"[*_~`]", "", v or "")).strip()


def order_message(order):
    shipping = 0 if order.total >= settings.FREE_SHIPPING else settings.SHIPPING_FEE
    lines = [f"🛒 *Nouvelle commande {order.reference}*", "", "👤 *Client*", f"Nom : {one_line(order.full_name)}",
             f"Téléphone : {one_line(order.phone)}"]
    if order.email:
        lines.append(f"E-mail : {order.email}")
    lines += ["", "📍 *Livraison*", f"Ville : {one_line(order.city)}", f"Adresse : {one_line(order.address)}"]
    if order.note:
        lines.append(f"Note : {one_line(order.note)}")
    lines += ["", "📦 *Articles*"]
    lines += [f"• {i.quantity} × {i.product_name} — {money(i.subtotal)}" for i in order.items.all()]
    lines += ["", f"Sous-total : {money(order.total)}", f"Livraison : {money(shipping) if shipping else 'Gratuite'}",
              f"*Total à payer : {money(order.total + shipping)}*", f"Paiement : {order.get_payment_method_display()}"]
    digits = clean_number(order.phone)
    if 10 <= len(digits) <= 15:
        lines += ["", f"Répondre au client : https://wa.me/{digits}"]
    return "\n".join(lines)


def notify_order(order_id):
    """Envoie la commande au numéro configuré et enregistre le résultat. Ne lève jamais d'exception."""
    try:
        conf = ShopSettings.load()
        if not (conf.whatsapp_enabled and conf.whatsapp_number):
            Order.objects.filter(pk=order_id).update(
                whatsapp_status=Order.Whatsapp.NONE, whatsapp_error="Notifications désactivées dans Paramètres.")
            return
        order = Order.objects.prefetch_related("items").get(pk=order_id)
        send_text(conf.whatsapp_number, order_message(order))
        result = {"whatsapp_status": Order.Whatsapp.SENT, "whatsapp_error": ""}
    except WhatsappError as e:
        log.warning("WhatsApp, commande %s : %s", order_id, e)
        result = {"whatsapp_status": Order.Whatsapp.FAILED, "whatsapp_error": str(e)[:255]}
    except Exception:
        log.exception("WhatsApp, commande %s", order_id)
        result = {"whatsapp_status": Order.Whatsapp.FAILED, "whatsapp_error": "Erreur interne."}
    Order.objects.filter(pk=order_id).update(**result)


def notify_order_async(order_id):
    """En arrière-plan : le client n'attend pas WhatsApp et une panne ne bloque pas sa commande."""
    def run():
        try:
            notify_order(order_id)
        finally:
            connection.close()
    threading.Thread(target=run).start()
