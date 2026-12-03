from decimal import Decimal

from django.db import models
from django.utils.text import slugify


def unique_slug(instance, value, field="slug"):
    base = slugify(value)[:180] or "item"
    slug, n = base, 2
    Model = instance.__class__
    while Model.objects.filter(**{field: slug}).exclude(pk=instance.pk).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


class Category(models.Model):
    name = models.CharField("nom", max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    icon = models.CharField("icône (emoji)", max_length=8, blank=True, default="🎧")
    image = models.ImageField(upload_to="categories/", blank=True, null=True)
    order = models.PositiveIntegerField("ordre", default=0)

    class Meta:
        ordering = ("order", "name")
        verbose_name = "catégorie"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    category = models.ForeignKey(
        Category, related_name="products", on_delete=models.PROTECT, verbose_name="catégorie"
    )
    name = models.CharField("nom", max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    brand = models.CharField("marque", max_length=80, blank=True)
    tagline = models.CharField("accroche", max_length=160, blank=True)
    description = models.TextField(blank=True)
    specs = models.JSONField(
        "caractéristiques", default=dict, blank=True,
        help_text='Ex : {"Autonomie": "30 h", "Bluetooth": "5.3"}',
    )
    price = models.DecimalField("prix (FCFA)", max_digits=12, decimal_places=0)
    old_price = models.DecimalField(
        "ancien prix", max_digits=12, decimal_places=0, null=True, blank=True
    )
    stock = models.PositiveIntegerField(default=0)
    image = models.ImageField("photo principale", upload_to="products/", blank=True, null=True)
    accent_color = models.CharField(
        "couleur d'accent", max_length=9, default="#0070cc",
        help_text="Couleur de fond utilisée sur la bannière du produit",
    )
    is_featured = models.BooleanField("mis en avant (accueil)", default=False)
    is_hero = models.BooleanField("dans le carrousel principal", default=False)
    is_active = models.BooleanField("publié", default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "produit"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name)
        super().save(*args, **kwargs)

    @property
    def discount_percent(self):
        if self.old_price and self.old_price > self.price:
            return int(round((1 - self.price / self.old_price) * 100))
        return 0

    @property
    def in_stock(self):
        return self.stock > 0

    def __str__(self):
        return self.name


class ProductImage(models.Model):
    """Photos supplémentaires (galerie) d'un produit."""
    product = models.ForeignKey(Product, related_name="images", on_delete=models.CASCADE)
    image = models.ImageField(upload_to="products/gallery/")
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("order", "id")
        verbose_name = "photo de galerie"

    def delete(self, *args, **kwargs):
        self.image.delete(save=False)
        super().delete(*args, **kwargs)

    def __str__(self):
        return f"Photo {self.pk} de {self.product}"


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        CONFIRMED = "confirmed", "Confirmée"
        SHIPPED = "shipped", "Expédiée"
        DELIVERED = "delivered", "Livrée"
        CANCELLED = "cancelled", "Annulée"

    class Payment(models.TextChoices):
        CASH = "cash", "Paiement à la livraison"
        MOMO = "momo", "MTN Mobile Money"
        OM = "om", "Orange Money"

    reference = models.CharField(max_length=20, unique=True, editable=False)
    full_name = models.CharField("nom complet", max_length=150)
    phone = models.CharField("téléphone", max_length=30)
    email = models.EmailField(blank=True)
    city = models.CharField("ville", max_length=80)
    address = models.CharField("adresse", max_length=255)
    note = models.TextField(blank=True)
    payment_method = models.CharField(
        max_length=10, choices=Payment.choices, default=Payment.CASH
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    total = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal("0"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Whatsapp(models.TextChoices):
        NONE = "", "Non envoyé"
        PENDING = "pending", "Envoi en cours"
        SENT = "sent", "Envoyé"
        FAILED = "failed", "Échec"

    whatsapp_status = models.CharField(
        "notification WhatsApp", max_length=10, choices=Whatsapp.choices, blank=True, default="", editable=False
    )
    whatsapp_error = models.CharField(max_length=255, blank=True, default="", editable=False)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "commande"

    def save(self, *args, **kwargs):
        if not self.reference:
            import secrets
            self.reference = "BS-" + secrets.token_hex(4).upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.reference


class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE)
    product = models.ForeignKey(Product, null=True, on_delete=models.SET_NULL)
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=12, decimal_places=0)
    quantity = models.PositiveIntegerField(default=1)

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} × {self.product_name}"


class ShopSettings(models.Model):
    """Réglages de la boutique (une seule ligne), modifiables depuis le dashboard admin."""
    whatsapp_number = models.CharField("numéro qui reçoit les commandes", max_length=20, blank=True, default="686310161")
    whatsapp_enabled = models.BooleanField("notifications WhatsApp actives", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "réglages de la boutique"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def __str__(self):
        return "Réglages"
