from django.contrib import admin

from .models import Category, Order, OrderItem, Product, ProductImage


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "icon", "order")
    list_editable = ("order",)
    prepopulated_fields = {"slug": ("name",)}


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    inlines = [ProductImageInline]
    list_display = ("name", "category", "brand", "price", "stock", "is_featured", "is_hero", "is_active")
    list_filter = ("category", "is_active", "is_featured", "is_hero", "brand")
    list_editable = ("price", "stock", "is_featured", "is_hero", "is_active")
    search_fields = ("name", "brand")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("product", "product_name", "unit_price", "quantity")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("reference", "full_name", "phone", "city", "total", "status", "created_at")
    list_filter = ("status", "payment_method", "city")
    search_fields = ("reference", "full_name", "phone")
    inlines = [OrderItemInline]
