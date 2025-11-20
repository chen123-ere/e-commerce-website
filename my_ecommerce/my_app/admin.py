from django.contrib import admin
from django import forms
from django.utils.safestring import mark_safe
from django.contrib.auth.admin import UserAdmin  # 导入Django内置的UserAdmin
from .models import Category, Product, Order, CartItem, Profile, TransactionLog, User  # 导入自定义User


# ✅ 注册自定义User模型（关键步骤）
@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'phone', 'is_admin', 'is_active')
    list_filter = ('is_admin', 'is_active', 'groups')  # 替换is_staff为is_admin
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('个人信息', {'fields': ('email', 'phone')}),
        ('权限', {'fields': ('is_admin', 'is_active', 'groups', 'user_permissions')}),
        ('重要日期', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'phone', 'password1', 'password2'),
        }),
    )


# ✅ 自定义图片上传Widget（支持粘贴和拖拽）
class CustomImageWidget(forms.ClearableFileInput):
    template_name = "admin/custom_image_widget.html"  # 指定自定义模板路径


# ✅ 自定义表单，让产品 image 字段使用上面的 Widget
class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = "__all__"
        widgets = {
            "image": CustomImageWidget,
        }


# ✅ 分类管理
@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "created_at", "updated_at")
    search_fields = ("name",)
    ordering = ("-created_at",)


# ✅ 产品管理
@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm  # 使用自定义表单
    list_display = ("id", "name", "price", "category", "stock", "image_preview", "created_at", "updated_at")
    search_fields = ("name",)
    list_filter = ("category",)
    ordering = ("-created_at",)

    def image_preview(self, obj):
        if obj.image:
            return mark_safe(f'<img src="{obj.image.url}" style="width:60px; height:60px; border-radius:5px; object-fit:cover;">')
        return "无图片"
    image_preview.short_description = "预览图"


# ✅ 订单管理（修正多商品订单场景优化）
@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "order_number",
        "user",
        "total_price",
        "status",
        "trade_no",
        "paid_at",
        "refunded_at",
        "created_at",
        "product_list"
    )
    list_filter = ("status", "created_at")
    search_fields = ("id", "order_number", "user__username", "items__product__name", "trade_no")
    ordering = ("-created_at",)
    readonly_fields = ("created_at", "updated_at", "paid_at", "refunded_at")

    def product_list(self, obj):
        items = obj.items.all()
        if not items:
            return "无商品"
        return ", ".join([f"{item.product.name} x{item.quantity}" for item in items])
    product_list.short_description = "商品列表"


# ✅ 购物车项管理
@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "product", "quantity", "created_at", "updated_at")
    search_fields = ("user__username", "product__name")
    ordering = ("-created_at",)


# ✅ 用户资料管理
@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "phone", "address")
    search_fields = ("user__username", "phone")
    ordering = ("user__username",)


# ✅ 交易日志管理
@admin.register(TransactionLog)
class TransactionLogAdmin(admin.ModelAdmin):
    list_display = ("id", "transaction_type", "order", "user", "status", "created_at")
    list_filter = ("transaction_type", "status")
    search_fields = ("order__id", "user__username")
    readonly_fields = ("request_data", "response_data", "error_message", "created_at")
    ordering = ("-created_at",)




