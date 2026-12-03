from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from .models import Category, Order, Product, ProductImage, ShopSettings
from .serializers import (
    ProductImageSerializer, CategorySerializer, OrderSerializer, OrderStatusSerializer, ProductSerializer,
    ShopSettingsSerializer,
)
from .whatsapp import WhatsappError, notify_order, send_text


class IsStaffOrReadOnly(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


def is_staff(request):
    return bool(request.user and request.user.is_authenticated and request.user.is_staff)


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = (IsStaffOrReadOnly,)
    lookup_field = "slug"
    pagination_class = None

    def get_queryset(self):
        return Category.objects.annotate(
            product_count=Count("products", filter=Q(products__is_active=True))
        ).order_by("order", "name")

    def destroy(self, request, *args, **kwargs):
        cat = self.get_object()
        if cat.products.exists():
            return Response(
                {"detail": "Impossible : cette catégorie contient encore des produits."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class ProductViewSet(viewsets.ModelViewSet):
    """
    Public : liste / détail des produits publiés.
    Admin (staff) : CRUD complet, voit aussi les produits non publiés.
    Filtres : ?category=<slug>&featured=1&hero=1&brand=...&search=...&ordering=price
    """
    serializer_class = ProductSerializer
    permission_classes = (IsStaffOrReadOnly,)
    lookup_field = "slug"
    search_fields = ("name", "brand", "tagline", "description")
    ordering_fields = ("price", "created_at", "name", "stock")

    def get_queryset(self):
        qs = Product.objects.select_related("category").prefetch_related("images")
        p = self.request.query_params
        # Le staff voit tout en détail/édition ; en liste seulement avec ?all=1
        staff_sees_all = is_staff(self.request) and (self.action != "list" or p.get("all") == "1")
        if not staff_sees_all:
            qs = qs.filter(is_active=True)
        if p.get("category"):
            qs = qs.filter(category__slug=p["category"])
        if p.get("featured") == "1":
            qs = qs.filter(is_featured=True)
        if p.get("hero") == "1":
            qs = qs.filter(is_hero=True)
        if p.get("promo") == "1":
            qs = qs.filter(old_price__gt=F("price"))
        if p.get("brand"):
            qs = qs.filter(brand__iexact=p["brand"])
        if p.get("min_price"):
            qs = qs.filter(price__gte=p["min_price"])
        if p.get("max_price"):
            qs = qs.filter(price__lte=p["max_price"])
        return qs

    @action(detail=True, methods=["get"])
    def related(self, request, slug=None):
        product = self.get_object()
        qs = (
            Product.objects.filter(is_active=True, category=product.category)
            .exclude(pk=product.pk)[:8]
        )
        return Response(self.get_serializer(qs, many=True).data)

    @action(detail=True, methods=["post"], url_path="images",
            permission_classes=[permissions.IsAdminUser])
    def add_images(self, request, slug=None):
        """Ajoute une ou plusieurs photos à la galerie (champ multipart « images »)."""
        product = self.get_object()
        files = request.FILES.getlist("images")
        if not files:
            return Response({"detail": "Aucune photo envoyée."}, status=status.HTTP_400_BAD_REQUEST)
        start = product.images.count()
        created = []
        for i, f in enumerate(files):
            ser = ProductImageSerializer(data={"image": f, "order": start + i}, context={"request": request})
            ser.is_valid(raise_exception=True)
            created.append(ser.save(product=product))
        return Response(ProductImageSerializer(created, many=True, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"images/(?P<image_id>\d+)",
            permission_classes=[permissions.IsAdminUser])
    def delete_image(self, request, slug=None, image_id=None):
        product = self.get_object()
        img = product.images.filter(pk=image_id).first()
        if not img:
            return Response(status=status.HTTP_404_NOT_FOUND)
        img.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="images/make-main",
            permission_classes=[permissions.IsAdminUser])
    def make_main(self, request, slug=None):
        """Échange une photo de la galerie avec la photo principale."""
        product = self.get_object()
        img = product.images.filter(pk=request.data.get("image_id")).first()
        if not img:
            return Response(status=status.HTTP_404_NOT_FOUND)
        old_main = product.image.name if product.image else None
        product.image.name, img.image.name = img.image.name, old_main
        product.save(update_fields=["image"])
        if old_main:
            img.save(update_fields=["image"])
        else:
            ProductImage.objects.filter(pk=img.pk).delete()
        fresh = Product.objects.prefetch_related("images").get(pk=product.pk)
        return Response(self.get_serializer(fresh).data)

    @action(detail=False, methods=["get"])
    def brands(self, request):
        brands = (
            Product.objects.filter(is_active=True).exclude(brand="")
            .values_list("brand", flat=True).distinct().order_by("brand")
        )
        return Response(list(brands))


class OrderViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                   mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    POST /api/orders/ : n'importe quel visiteur passe commande.
    GET  /api/orders/ : réservé à l'admin.
    PATCH /api/orders/<id>/status/ : l'admin change le statut.
    """
    queryset = Order.objects.prefetch_related("items")
    serializer_class = OrderSerializer
    filterset_fields = ("status",)
    search_fields = ("reference", "full_name", "phone", "city")

    def get_permissions(self):
        if self.action == "create":
            return [permissions.AllowAny()]
        return [permissions.IsAdminUser()]

    @action(detail=True, methods=["patch"])
    def status(self, request, pk=None):
        order = self.get_object()
        old = order.status
        ser = OrderStatusSerializer(order, data=request.data)
        ser.is_valid(raise_exception=True)
        new = ser.validated_data["status"]
        # Remise en stock si la commande est annulée
        if new == Order.Status.CANCELLED and old != Order.Status.CANCELLED:
            for item in order.items.select_related("product"):
                if item.product:
                    item.product.stock = F("stock") + item.quantity
                    item.product.save(update_fields=["stock"])
        ser.save()
        return Response(OrderSerializer(order).data)

    @action(detail=True, methods=["post"])
    def notify(self, request, pk=None):
        """Renvoie la commande sur WhatsApp."""
        order = self.get_object()
        notify_order(order.pk)
        order.refresh_from_db()
        return Response(self.get_serializer(order).data)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def me(request):
    u = request.user
    return Response({
        "id": u.id, "username": u.username, "email": u.email,
        "is_staff": u.is_staff, "full_name": u.get_full_name(),
    })


@api_view(["GET"])
@permission_classes([permissions.IsAdminUser])
def dashboard_stats(request):
    now = timezone.now()
    valid = Order.objects.exclude(status=Order.Status.CANCELLED)
    last30 = valid.filter(created_at__gte=now - timedelta(days=30))

    # Ventes par jour sur 14 jours
    days = []
    for i in range(13, -1, -1):
        d = (now - timedelta(days=i)).date()
        day_qs = valid.filter(created_at__date=d)
        days.append({
            "date": d.isoformat(),
            "revenue": int(day_qs.aggregate(s=Sum("total"))["s"] or 0),
            "orders": day_qs.count(),
        })

    top = (
        Product.objects.annotate(
            sold=Sum("orderitem__quantity",
                     filter=~Q(orderitem__order__status=Order.Status.CANCELLED))
        ).filter(sold__gt=0).order_by("-sold")[:5]
    )

    return Response({
        "revenue_total": int(valid.aggregate(s=Sum("total"))["s"] or 0),
        "revenue_30d": int(last30.aggregate(s=Sum("total"))["s"] or 0),
        "orders_total": Order.objects.count(),
        "orders_pending": Order.objects.filter(status=Order.Status.PENDING).count(),
        "products_total": Product.objects.count(),
        "products_active": Product.objects.filter(is_active=True).count(),
        "low_stock": ProductSerializer(
            Product.objects.filter(stock__lte=5).order_by("stock")[:6], many=True,
            context={"request": request},
        ).data,
        "top_products": [{"name": p.name, "sold": p.sold} for p in top],
        "sales_by_day": days,
        "recent_orders": OrderSerializer(Order.objects.all()[:6], many=True).data,
        "staff_count": get_user_model().objects.filter(is_staff=True).count(),
    })


@api_view(["GET", "PATCH"])
@permission_classes([permissions.IsAdminUser])
def shop_settings(request):
    conf = ShopSettings.load()
    if request.method == "PATCH":
        ser = ShopSettingsSerializer(conf, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    return Response(ShopSettingsSerializer(conf).data)


@api_view(["POST"])
@permission_classes([permissions.IsAdminUser])
def shop_settings_test(request):
    """Envoie un message d'essai au numéro enregistré."""
    conf = ShopSettings.load()
    if not conf.whatsapp_number:
        return Response({"detail": "Aucun numéro enregistré."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        send_text(conf.whatsapp_number, "✅ Belius Store : les commandes arriveront sur ce numéro.")
    except WhatsappError as e:
        return Response({"detail": str(e)}, status=status.HTTP_502_BAD_GATEWAY)
    return Response({"detail": "Message d'essai envoyé."})
