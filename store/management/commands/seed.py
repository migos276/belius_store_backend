"""
python manage.py seed            -> crée l'admin, les catégories, des produits et des commandes de démo
python manage.py seed --no-orders
"""
import random
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from store.models import Category, Order, OrderItem, Product

CATEGORIES = [
    ("Casques", "🎧", "Casques audio sans fil, gaming et studio."),
    ("Écouteurs", "🎵", "Écouteurs true wireless et intra-auriculaires."),
    ("Chargeurs", "⚡", "Chargeurs rapides USB-C, sans fil et multiports."),
    ("Batteries externes", "🔋", "Powerbanks haute capacité pour vos déplacements."),
    ("Enceintes", "🔊", "Enceintes Bluetooth portables et barres de son."),
    ("Montres connectées", "⌚", "Montres et bracelets connectés."),
    ("Bouilloires", "☕", "Bouilloires électriques rapides et design."),
    ("Câbles & accessoires", "🔌", "Câbles, adaptateurs et supports."),
]

PRODUCTS = [
    # name, cat, brand, tagline, price, old_price, stock, color, featured, hero, specs
    ("Pulse X Pro — Casque sans fil", "Casques", "Belius Audio",
     "Réduction de bruit active. 40 h d'autonomie.", 89000, 115000, 14, "#0b1f4b", True, True,
     {"Autonomie": "40 h", "Bluetooth": "5.3", "Réduction de bruit": "Active (ANC)", "Poids": "250 g"}),
    ("Sony WH-1000XM5", "Casques", "Sony", "La référence de la réduction de bruit.", 235000, 260000, 6,
     "#1c1c1c", True, False, {"Autonomie": "30 h", "Charge rapide": "3 min = 3 h", "Poids": "250 g"}),
    ("Nova Gaming H7", "Casques", "Nova", "Son surround 7.1 pour gamers.", 42000, None, 22,
     "#3b0a5c", False, False, {"Connexion": "USB / Jack 3.5", "Micro": "Amovible", "RGB": "Oui"}),
    ("AirBuds Lite", "Écouteurs", "Belius Audio", "Légers, puissants, prêts à tout.", 24500, 32000, 40,
     "#00439c", True, True, {"Autonomie": "6 h + 24 h boîtier", "Étanchéité": "IPX5", "Bluetooth": "5.3"}),
    ("Samsung Galaxy Buds3", "Écouteurs", "Samsung", "Son Hi-Fi et ANC intelligent.", 98000, None, 9,
     "#2d2d2d", True, False, {"Autonomie": "7 h", "ANC": "Oui", "Charge sans fil": "Oui"}),
    ("JBL Tune Flex", "Écouteurs", "JBL", "Le son JBL Pure Bass.", 52000, 59000, 3,
     "#ff5a00", False, False, {"Autonomie": "8 h", "Étanchéité": "IPX4"}),
    ("Chargeur GaN 65W 3 ports", "Chargeurs", "Anker", "Un seul chargeur pour tout charger.", 27500, 35000, 30,
     "#0d3b2e", True, False, {"Puissance": "65 W", "Ports": "2 × USB-C, 1 × USB-A", "Technologie": "GaN"}),
    ("Chargeur sans fil 3-en-1", "Chargeurs", "Belius", "Téléphone, montre et écouteurs.", 31000, None, 12,
     "#1a1a2e", False, False, {"Puissance": "15 W", "Compatibilité": "Qi / MagSafe"}),
    ("Chargeur rapide 25W USB-C", "Chargeurs", "Samsung", "Super Fast Charging.", 12000, 15000, 55,
     "#24324a", False, False, {"Puissance": "25 W", "Port": "USB-C"}),
    ("PowerCore 20 000 mAh", "Batteries externes", "Anker", "Jusqu'à 5 recharges de smartphone.", 26000, 30000, 18,
     "#0a2540", True, True, {"Capacité": "20 000 mAh", "Sortie": "22.5 W", "Ports": "USB-C + 2 USB-A"}),
    ("MagPack 10 000 mAh", "Batteries externes", "Belius", "Magnétique, fine, élégante.", 21500, None, 4,
     "#4a1942", False, False, {"Capacité": "10 000 mAh", "Charge sans fil": "15 W"}),
    ("Boom Box Mini", "Enceintes", "Belius Audio", "Le son qui fait bouger la fête.", 45000, 55000, 11,
     "#002f6c", True, False, {"Puissance": "30 W", "Autonomie": "16 h", "Étanchéité": "IP67"}),
    ("JBL Flip 6", "Enceintes", "JBL", "Puissante, étanche, iconique.", 85000, 95000, 7,
     "#b30000", True, False, {"Puissance": "30 W", "Autonomie": "12 h", "Étanchéité": "IP67"}),
    ("Fit Watch S2", "Montres connectées", "Belius", "Santé, sport, notifications.", 38000, 45000, 16,
     "#123524", True, False, {"Écran": "AMOLED 1.43\"", "Autonomie": "10 jours", "GPS": "Intégré"}),
    ("Bouilloire inox 1,7 L", "Bouilloires", "Belius Home", "Eau bouillante en 3 minutes.", 18500, 22000, 25,
     "#3a3a3a", False, False, {"Capacité": "1,7 L", "Puissance": "2200 W", "Arrêt auto": "Oui"}),
    ("Bouilloire en verre LED", "Bouilloires", "Belius Home", "Éclairage LED bleu pendant la chauffe.", 21000, None, 10,
     "#004b6b", True, False, {"Capacité": "1,8 L", "Puissance": "2000 W", "Matière": "Verre borosilicate"}),
    ("Câble USB-C tressé 2 m", "Câbles & accessoires", "Belius", "Robuste, charge rapide 100 W.", 6500, 8000, 120,
     "#262626", False, False, {"Longueur": "2 m", "Puissance": "100 W"}),
    ("Support téléphone voiture", "Câbles & accessoires", "Belius", "Fixation magnétique 360°.", 9000, None, 2,
     "#2b2b40", False, False, {"Fixation": "Grille d'aération", "Rotation": "360°"}),
]

CITIES = ["Douala", "Yaoundé", "Bafoussam", "Garoua", "Kribi", "Limbé"]
NAMES = ["Arnaud T.", "Grace M.", "Junior N.", "Sandrine E.", "Paul K.", "Mireille F.", "Boris A."]


class Command(BaseCommand):
    help = "Remplit la base avec des données de démonstration Belius Store"

    def add_arguments(self, parser):
        parser.add_argument("--no-orders", action="store_true")

    def handle(self, *args, **opts):
        User = get_user_model()
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "admin@belius.store", "belius2026")
            self.stdout.write(self.style.SUCCESS("Admin créé : admin / belius2026"))

        cats = {}
        for i, (name, icon, desc) in enumerate(CATEGORIES):
            cats[name], _ = Category.objects.get_or_create(
                name=name, defaults={"icon": icon, "description": desc, "order": i}
            )

        for (name, cat, brand, tagline, price, old, stock, color, feat, hero, specs) in PRODUCTS:
            Product.objects.get_or_create(
                name=name,
                defaults=dict(
                    category=cats[cat], brand=brand, tagline=tagline,
                    description=f"{tagline} {name} de {brand} : qualité premium, garantie 12 mois "
                                f"et livraison rapide partout au Cameroun.",
                    price=price, old_price=old, stock=stock, accent_color=color,
                    is_featured=feat, is_hero=hero, specs=specs,
                ),
            )
        self.stdout.write(self.style.SUCCESS(f"{Product.objects.count()} produits en base."))

        if opts["no_orders"] or Order.objects.exists():
            return

        products = list(Product.objects.all())
        now = timezone.now()
        statuses = ["pending", "confirmed", "shipped", "delivered", "delivered", "delivered", "cancelled"]
        for _ in range(28):
            order = Order.objects.create(
                full_name=random.choice(NAMES), phone=f"6{random.randint(50000000, 99999999)}",
                city=random.choice(CITIES), address="Quartier Akwa, rue 12",
                payment_method=random.choice(["cash", "momo", "om"]),
                status=random.choice(statuses),
            )
            total = 0
            for p in random.sample(products, random.randint(1, 3)):
                q = random.randint(1, 2)
                OrderItem.objects.create(order=order, product=p, product_name=p.name,
                                         unit_price=p.price, quantity=q)
                total += p.price * q
            Order.objects.filter(pk=order.pk).update(
                total=total, created_at=now - timedelta(days=random.randint(0, 13), hours=random.randint(0, 20))
            )
        self.stdout.write(self.style.SUCCESS("28 commandes de démo créées."))
