import json

from django.conf import settings
from django.db import transaction
from rest_framework import serializers

from .models import Category, Order, OrderItem, Product, ProductImage, ShopSettings
from .whatsapp import clean_number, notify_order_async


class CategorySerializer(serializers.ModelSerializer):
    product_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "description", "icon", "image", "order", "product_count")
        read_only_fields = ("slug",)


class JSONStringField(serializers.JSONField):
    """Accepte un objet JSON ou une chaîne JSON (utile en multipart/form-data)."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            data = data.strip() or "{}"
            try:
                data = json.loads(data)
            except ValueError:
                raise serializers.ValidationError("JSON invalide.")
        if not isinstance(data, dict):
            raise serializers.ValidationError("Les caractéristiques doivent être un objet clé/valeur.")
        return data


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ("id", "image", "order")


class ProductSerializer(serializers.ModelSerializer):
    images = ProductImageSerializer(many=True, read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.CharField(source="category.slug", read_only=True)
    discount_percent = serializers.IntegerField(read_only=True)
    in_stock = serializers.BooleanField(read_only=True)
    specs = JSONStringField(required=False)
    remove_image = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Product
        fields = (
            "id", "name", "slug", "brand", "tagline", "description", "specs",
            "price", "old_price", "stock", "image", "images", "accent_color",
            "is_featured", "is_hero", "is_active",
            "category", "category_name", "category_slug",
            "discount_percent", "in_stock", "created_at", "updated_at", "remove_image",
        )
        read_only_fields = ("slug", "created_at", "updated_at")

    def update(self, instance, validated_data):
        if validated_data.pop("remove_image", False) and "image" not in validated_data:
            instance.image.delete(save=False)
            instance.image = None
        return super().update(instance, validated_data)

    def validate(self, attrs):
        # La photo principale est obligatoire à la création et ne peut pas être retirée
        if self.instance is None and not attrs.get("image"):
            raise serializers.ValidationError({"image": "La photo principale du produit est obligatoire."})
        if self.instance is not None and attrs.get("remove_image") and "image" not in attrs:
            raise serializers.ValidationError({"image": "Un produit doit garder une photo principale. Remplacez-la plutôt."})
        return attrs

    def create(self, validated_data):
        validated_data.pop("remove_image", None)
        return super().create(validated_data)


class OrderItemSerializer(serializers.ModelSerializer):
    subtotal = serializers.DecimalField(max_digits=14, decimal_places=0, read_only=True)

    class Meta:
        model = OrderItem
        fields = ("id", "product", "product_name", "unit_price", "quantity", "subtotal")
        read_only_fields = ("product_name", "unit_price")


class OrderCreateItemSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1, max_value=50)


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    lines = OrderCreateItemSerializer(many=True, write_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    payment_label = serializers.CharField(source="get_payment_method_display", read_only=True)

    class Meta:
        model = Order
        fields = (
            "id", "reference", "full_name", "phone", "email", "city", "address", "note",
            "payment_method", "payment_label", "status", "status_label", "total",
            "created_at", "items", "lines", "whatsapp_status", "whatsapp_error",
        )
        # Paiement uniquement à la livraison : le mode (« cash » par défaut) n'est pas choisi par le client
        read_only_fields = ("reference", "email", "payment_method", "total", "status", "created_at", "whatsapp_status", "whatsapp_error")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if not (request and request.user and request.user.is_staff):  # détail interne, pas pour le client
            data.pop("whatsapp_status", None)
            data.pop("whatsapp_error", None)
        return data

    def validate_lines(self, lines):
        if not lines:
            raise serializers.ValidationError("Le panier est vide.")
        for line in lines:
            p = line["product"]
            if p.stock < line["quantity"]:
                raise serializers.ValidationError(
                    f"Stock insuffisant pour « {p.name} » (reste {p.stock})."
                )
        return lines

    @transaction.atomic
    def create(self, validated_data):
        lines = validated_data.pop("lines")
        order = Order.objects.create(**validated_data)
        total = 0
        for line in lines:
            product = Product.objects.select_for_update().get(pk=line["product"].pk)
            qty = line["quantity"]
            if product.stock < qty:
                raise serializers.ValidationError({"lines": f"Stock insuffisant pour « {product.name} »."})
            OrderItem.objects.create(
                order=order, product=product, product_name=product.name,
                unit_price=product.price, quantity=qty,
            )
            product.stock -= qty
            product.save(update_fields=["stock"])
            total += product.price * qty
        order.total = total
        order.whatsapp_status = Order.Whatsapp.PENDING
        order.save(update_fields=["total", "whatsapp_status"])
        # Après validation en base : préviens la boutique sur WhatsApp
        transaction.on_commit(lambda: notify_order_async(order.pk))
        return order


class OrderStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ("status",)


class ShopSettingsSerializer(serializers.ModelSerializer):
    api_key_configured = serializers.SerializerMethodField()

    class Meta:
        model = ShopSettings
        fields = ("whatsapp_number", "whatsapp_enabled", "api_key_configured")

    def get_api_key_configured(self, obj):
        return bool(settings.CAREY_API_KEY)  # la clé elle-même ne quitte jamais le serveur

    def validate_whatsapp_number(self, value):
        if not value.strip():
            return ""
        number = clean_number(value)
        if not 10 <= len(number) <= 15:
            raise serializers.ValidationError("Numéro invalide. Exemple : 686310161 ou 237686310161.")
        return number[3:] if number.startswith("237") and len(number) == 12 else number

    def validate(self, attrs):
        enabled = attrs.get("whatsapp_enabled", getattr(self.instance, "whatsapp_enabled", False))
        number = attrs.get("whatsapp_number", getattr(self.instance, "whatsapp_number", ""))
        if enabled and not number:
            raise serializers.ValidationError("Indiquez un numéro pour activer les notifications.")
        return attrs
