from django.db import models
from django.core.validators import MinValueValidator
from django.conf import settings  # 导入配置
from django.utils import timezone
from django.core.validators import RegexValidator

from django.contrib.auth.models import AbstractUser

# 自定义User模型（必须命名为User，且继承AbstractUser）
class User(AbstractUser):
    # 新增自定义字段
    is_admin = models.BooleanField(default=False)  # 管理员标识
    phone = models.CharField(max_length=11, blank=True)  # 手机号

    # 可选：定义元数据
    class Meta:
        db_table = 'my_app_user'  # 显式指定表名（可选，确保与后续操作一致）

    def is_staff(self):
        # 复用Django内置is_staff，或直接使用is_admin
        return self.is_admin

class Address(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="addresses",
        verbose_name="所属用户"
    )
    receiver = models.CharField(max_length=50, verbose_name="收件人")
    phone = models.CharField(
        max_length=20,
        verbose_name="联系电话",
        validators=[RegexValidator(r'^1[3-9]\d{9}$', '请输入有效的手机号')]  # 新增：手机号格式验证
    )
    province = models.CharField(max_length=50, verbose_name="省份")
    city = models.CharField(max_length=50, verbose_name="城市")
    district = models.CharField(max_length=50, verbose_name="区/县")
    detail_address = models.TextField(verbose_name="详细地址")
    is_default = models.BooleanField(default=False, verbose_name="是否默认地址")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        verbose_name = "收货地址"
        verbose_name_plural = "收货地址"
        ordering = ['-is_default', '-updated_at']

    def __str__(self):
        return f"{self.receiver}的地址：{self.province}{self.city}{self.district}{self.detail_address}"

    def save(self, *args, **kwargs):
        if self.is_default:
            Address.objects.filter(user=self.user, is_default=True).exclude(id=self.id).update(is_default=False)
        super().save(*args, **kwargs)


class Category(models.Model):
    name = models.CharField(max_length=100, verbose_name="分类名称")
    description = models.TextField(blank=True, null=True, verbose_name="分类描述")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        verbose_name = "产品分类"
        verbose_name_plural = "产品分类"

    def __str__(self):
        return self.name


class Product(models.Model):
    name = models.CharField(max_length=200, verbose_name="产品名称")
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],  # 禁止负数价格
        verbose_name="产品价格"
    )
    image = models.ImageField(upload_to="product_imgs/", null=True, blank=True, verbose_name="商品图片")
    description = models.TextField(blank=True, null=True, verbose_name="产品描述")
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="products",
        verbose_name="所属分类"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")
    stock = models.IntegerField(default=0, verbose_name="库存数量")
    is_active = models.BooleanField(default=True, verbose_name="是否上架")  # 控制商品是否展示
    # 新增：冗余字段（提升查询效率）
    category_name = models.CharField(max_length=100, blank=True, null=True, verbose_name="分类名称（冗余）")
    min_price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="最低价格（规格商品用）", default=0)

    class Meta:
        verbose_name = "产品"
        verbose_name_plural = "产品"
        # 新增：复合索引（提升分类+上架状态查询效率）
        indexes = [
            models.Index(fields=["category", "is_active"]),
            models.Index(fields=["is_active"]),
        ]

    def __str__(self):
        return self.name

    # 新增：保存时同步分类名称（冗余字段维护）
    def save(self, *args, **kwargs):
        if self.category:
            self.category_name = self.category.name
        super().save(*args, **kwargs)


class Order(models.Model):
    STATUS_CHOICES = (
        ('pending_confirm', '待确认'),  # 新增：用户未提交确认
        ("pending", "待支付"),
        ("paying", "支付中"),
        ("paid", "已支付"),
        ("expired", "已过期"),
        ("cancelled", "已取消"),
        ("refunded", "已退款"),
        ("failed", "支付失败"),
        ("shipped", "已发货"),  # 新增：物流状态
        ("received", "已收货"), # 新增：物流状态
    )

    # 单商品/多商品兼容：移除原product外键，改为通过OrderItem关联
    # （⚠️ 若现有逻辑依赖单商品外键，需先评估影响，此处为**推荐优化**）
    # product = models.ForeignKey(...)  # 注释或删除

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="orders",
        verbose_name="下单用户"
    )

    order_number = models.CharField(max_length=50, unique=True, verbose_name="订单号")  # 新增：唯一订单号
    total_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        verbose_name="订单总价"
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending_confirm",
        verbose_name="订单状态"
    )

    address = models.ForeignKey(  # 替换原address_snapshot，关联Address模型
        Address,
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="收货地址"
    )
    # 兼容历史数据：保留快照字段
    address_snapshot = models.TextField(
        verbose_name="收货地址快照",
        null=True,
        blank=True
    )
    receiver = models.CharField(
        max_length=100,
        verbose_name="收货人",
        null=True,
        blank=True
    )
    phone = models.CharField(
        max_length=20,
        verbose_name="联系电话",
        null=True,
        blank=True
    )

    expire_time = models.DateTimeField(blank=True, null=True, verbose_name="订单过期时间")
    paid_at = models.DateTimeField(blank=True, null=True, verbose_name="支付时间")
    refunded_at = models.DateTimeField(blank=True, null=True, verbose_name="退款时间")
    shipped_at = models.DateTimeField(blank=True, null=True, verbose_name="发货时间")  # 新增
    received_at = models.DateTimeField(blank=True, null=True, verbose_name="收货时间") # 新增
    fail_reason = models.TextField(blank=True, null=True, verbose_name="支付失败原因")

    trade_no = models.CharField(max_length=64, blank=True, null=True, verbose_name="支付交易号")
    logistics_no = models.CharField(max_length=50, null=True, blank=True, verbose_name="物流单号")
    refund_reason = models.CharField(max_length=500, null=True, blank=True, verbose_name="退款原因")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")
    extra_data = models.JSONField(default=dict, blank=True, null=True, verbose_name="额外数据")

    description = models.TextField(blank=True, null=True, default="", verbose_name="订单描述")  # 用于记录商品摘要等信息

    class Meta:
        verbose_name = "订单"
        verbose_name_plural = "订单"
        ordering = ['-created_at']
        # 新增：复合索引（提升用户+状态查询效率）
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["order_number"]),
        ]

    def __str__(self):
        return f"订单-{self.order_number}（{self.user.username}）"

    # 新增：生成唯一订单号（可结合时间+用户ID）
    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = f"ORD{timezone.now().strftime('%Y%m%d%H%M%S')}{self.user.id % 1000:03d}"
        super().save(*args, **kwargs)


# 订单商品明细（支持多商品订单）
class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.CASCADE, verbose_name="关联订单")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, verbose_name="商品")
    quantity = models.IntegerField(validators=[MinValueValidator(1)], verbose_name="数量")
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="购买时单价")  # 记录下单时价格

    class Meta:
        verbose_name = "订单商品明细"
        verbose_name_plural = "订单商品明细"

    @property
    def total_price(self):
        return self.quantity * self.price


class CartItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart_items", verbose_name="所属用户")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="cart_items", verbose_name="商品")
    quantity = models.IntegerField(default=1, validators=[MinValueValidator(1)], verbose_name="购买数量")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="添加时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")
    is_selected = models.BooleanField(default=True, verbose_name="是否选中")  # 支持购物车勾选

    class Meta:
        verbose_name = "购物车项"
        verbose_name_plural = "购物车项"
        unique_together = ("user", "product")  # 同一用户不能重复添加同一商品

    def __str__(self):
        return f"{self.user.username} - {self.quantity}件 {self.product.name}"

    @property
    def total_price(self):
        return self.quantity * self.product.price


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    avatar = models.ImageField(upload_to='avatars/', default='avatars/default.png', verbose_name="头像")
    bio = models.TextField(blank=True, null=True, verbose_name="个人简介")
    # 个人资料中的电话和地址为默认信息，实际下单以地址模型为准
    phone = models.CharField(max_length=20, blank=True, null=True, verbose_name="联系电话")
    address = models.CharField(max_length=255, blank=True, null=True, verbose_name="默认地址")

    class Meta:
        verbose_name = "用户资料"
        verbose_name_plural = "用户资料"

    def __str__(self):
        return f"{self.user.username}的资料"





class TransactionLog(models.Model):
    TYPE_CHOICES = (
        ("payment", "支付请求"),
        ("refund", "退款请求"),
        ("shipping", "物流查询"),  # 新增：物流类型
    )

    STATUS_CHOICES = (
        ("success", "成功"),
        ("failed", "失败"),
        ("processing", "处理中"),  # 新增：中间状态
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="发起用户"
    )

    order = models.ForeignKey(
        "Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="关联订单"
    )

    transaction_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        verbose_name="交易类型"
    )

    # 替换TextField为JSONField（更规范的结构化存储）
    request_data = models.JSONField(default=dict, verbose_name="请求参数")
    response_data = models.JSONField(default=dict, blank=True, null=True, verbose_name="返回数据")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="processing", verbose_name="执行状态")
    error_message = models.TextField(blank=True, null=True, verbose_name="错误信息")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="记录时间")

    class Meta:
        verbose_name = "交易日志"
        verbose_name_plural = "交易日志"

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.order_id or '无订单'} - {self.status}"


