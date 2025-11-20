# my_app/urls.py
from django.urls import path
from . import views
from django.shortcuts import redirect


urlpatterns = [
    path('', lambda request: redirect('product_list')),
    path('products/list/', views.product_list, name='product_list'),
    path('products/<int:product_id>/', views.product_detail, name='product_detail'),
    path('product-form/', views.product_form_view, name='product_form'),
    path('product-form/<int:product_id>/', views.product_form_view, name='product_edit'),  # 新增编辑路由
    # 支持单商品（product_id）和多商品（order_id）结算
    path('orders/create/<int:product_id>/', views.order_create, name='order_create_single'),  # 临时修改名称
    # 多商品订单
    path('orders/create/order/<int:order_id>/', views.order_create, name='order_create_multi'),
    path('orders/history/', views.order_history, name='order_history'),
    path('orders/cancel/<int:order_id>/', views.cancel_order, name='cancel_order'),
    path('orders/delete/<int:order_id>/', views.delete_order, name='delete_order'),
    path('orders/bulk_delete/', views.bulk_delete_orders, name='bulk_delete_orders'),
    path('orders/pay/<int:order_id>/', views.order_pay, name='order_pay'),
    path('orders/pay/product/<int:product_id>/', views.order_pay, name='order_pay_product'),
    path('orders/detail/<int:order_id>/', views.order_detail, name='order_detail'),
    path('orders/refund/<int:order_id>/', views.order_refund, name='order_refund_confirm'),
    path('orders/<int:order_id>/ship/', views.order_ship, name='order_ship'),
    path('pay/success/', views.pay_success, name='pay_success'),
    path('pay/notify/', views.pay_success, name='pay_notify'),
    path('cart/', views.cart_list, name='cart_list'),
    path('cart/add/<int:product_id>/', views.add_to_cart, name='add_to_cart'),
    path('cart/update/<int:cart_item_id>/', views.update_cart_quantity, name='update_cart_quantity'),
    path('cart/delete/<int:cart_item_id>/', views.delete_cart_item, name='delete_cart_item'),
    path('cart/checkout/', views.cart_checkout, name='cart_checkout'),
    path('cart/count/', views.cart_count, name='cart_count'),
    path('cart/clear/', views.clear_cart, name='clear_cart'),  # 新增：清空购物车路由
    path('register/', views.register, name='register'),
    path('profile/', views.profile, name='profile'),
    path('profile/edit/', views.profile_edit, name='profile_edit'),
    path('register/', views.register, name='register'),
    path('addresses/', views.address_list, name='address_list'),  # 地址列表
    path('addresses/create/', views.address_create, name='address_create'),  # 新增地址
    path('addresses/<int:address_id>/edit/', views.address_edit, name='address_edit'),  # 编辑地址
    path('addresses/<int:address_id>/delete/', views.address_delete, name='address_delete'),  # 删除地址
]

