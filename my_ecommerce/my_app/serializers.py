# my_app/serializers.py
from rest_framework import serializers
from rest_framework.fields import DecimalField
from .models import Product, Category, Order

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = "__all__"

class ProductSerializer(serializers.ModelSerializer):
    price = DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    category_name = serializers.CharField(source="category.name", read_only=True, allow_null=True)

    class Meta:
        model = Product
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_stock(self, value):
        if value < 0:
            raise serializers.ValidationError("库存不能为负数")
        return value

class OrderSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_price = serializers.DecimalField(source="product.price", max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Order
        fields = ["id", "product", "product_name", "product_price", "quantity", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at", "status"]

    def validate(self, data):
        product = data["product"]
        quantity = data["quantity"]
        if quantity <= 0:
            raise serializers.ValidationError({"quantity": "购买数量必须大于 0"})
        if quantity > product.stock:
            raise serializers.ValidationError({"quantity": f"库存不足！当前库存: {product.stock}"})
        return data

