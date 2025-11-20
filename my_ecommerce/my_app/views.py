# my_app/views.py
import json
import urllib.parse
import logging
from django.db.models import Q

from django.contrib.auth import get_user_model
import re


from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse, HttpResponseBadRequest
from django.db import transaction
from django.utils import timezone
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt

from .models import Product, Category, Order, CartItem, TransactionLog, OrderItem
from .forms import ProductForm, RegisterForm
from .serializers import ProductSerializer, OrderSerializer
from .utils import get_alipay_client, aes_encrypt, aes_decrypt
from .address_data import PROVINCES, CITIES, DISTRICTS #导入地址数据


logger = logging.getLogger(__name__)

# AES key used for passback_params encryption (示例 key)
ENCRYPT_KEY = "27D6UX8uaPuyITAFDvGUHg=="

# views.py 新增自定义装饰器
from django.contrib.auth.decorators import user_passes_test
from django.core.exceptions import PermissionDenied

# 检查是否为管理员
def is_admin(user):
    return user.is_authenticated and user.is_admin

# 管理员专用装饰器
admin_required = user_passes_test(is_admin, login_url='/login/')


@admin_required  # 替换原视图的装饰器
def product_form_view(request, product_id=None):  # 新增 product_id 参数，支持编辑
    # 编辑场景：根据 product_id 获取商品实例
    if product_id:
        product = get_object_or_404(Product, id=product_id)
    else:
        product = None  # 新增场景：无实例

    if request.method == 'POST':
        # 编辑时传递 instance 参数，新增时不传递
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            form.save()
            messages.success(request, f"商品已{'更新' if product else '新增'}")  # 区分提示
            return redirect('product_list')
    else:
        # 编辑时加载商品数据，新增时显示空表单
        form = ProductForm(instance=product)

    return render(request, 'my_app/product_form.html', {
        'form': form,
        'product': product  # 传递给模板，用于标题区分（新增/编辑）
    })


def product_list(request):
    category_id = request.GET.get('category_id')
    search_query = request.GET.get('search', '')
    products = Product.objects.all()

    queryset = Product.objects.filter(is_active=True).select_related("category")

    if category_id:
        queryset = queryset.filter(category_id=category_id)
    if search_query:
        queryset = queryset.filter(name__icontains=search_query)

    # 简单分页
    from django.core.paginator import Paginator
    paginator = Paginator(queryset, 9)
    page_number = request.GET.get('page')
    try:
        page_obj = paginator.page(page_number)
    except:
        page_obj = paginator.page(1)

    all_categories = Category.objects.all()

    return render(request, 'my_app/product_list.html', {
        'page_obj': page_obj,
        'all_categories': all_categories,
        'selected_category': category_id or '',
        'search_query': search_query
    })


def product_detail(request, product_id):
    # 核心修改：只允许访问已上架商品，未上架则提示并跳转
    try:
        product = Product.objects.get(id=product_id, is_active=True)
    except Product.DoesNotExist:
        messages.error(request, "该商品不存在或已下架 ❌")
        return redirect('product_list')  # 跳回商品列表，避免404

    # 相关商品也只显示已上架的（核心修改）
    related_products = (
        Product.objects.filter(category=product.category, is_active=True)  # 新增 is_active=True
        .exclude(id=product.id)
        .order_by("-created_at")[:4]
    )
    return render(request, "my_app/product_detail.html", {
        "product": product,
        "related_products": related_products
    })


@login_required
def order_create(request, product_id=None, order_id=None):
    """
    支持两种订单确认场景：
    1. 单商品订单：通过 product_id 进入
    2. 购物车合并订单：通过 order_id 进入（order.status 必须为 pending_confirm）
    """
    logger.info(f"order_create 接收参数：product_id={product_id}, order_id={order_id}")
    desc_list = []
    product_info = []

    # 单商品订单
    if product_id is not None:
        try:
            product = Product.objects.get(id=product_id, is_active=True)  # 强制校验上架状态
        except Product.DoesNotExist:
            messages.error(request, "该商品不存在或已下架，无法下单 ❌")
            return redirect('product_list')
        order = None
        if product.stock <= 0:
            messages.error(request, "该商品已售罄，无法下单 ❌")
            return redirect('product_detail', product_id=product_id)
        product_info.append({
            "name": product.name,
            "quantity": 1,  # 默认1件，后续从POST获取
            "price": product.price,
            "subtotal": product.price
        })

    # 多商品合并订单
    elif order_id is not None:
        order = get_object_or_404(
            Order,
            id=order_id,
            user=request.user,
            status='pending_confirm'
        )
        product = None
        order.cart_ids = []
        if order.description:
            if "|cart_ids=" in order.description:
                desc_part, cart_ids_part = order.description.split("|cart_ids=")
                order.cart_ids = [int(id_) for id_ in cart_ids_part.split(",") if id_.isdigit()]
                cart_items = CartItem.objects.filter(id__in=order.cart_ids, user=request.user)
                for item in cart_items:
                    if not item.product.is_active:
                        messages.error(request, f"购物车中商品『{item.product.name}』已下架，无法结算 ❌")
                        return redirect('cart_list')
                    desc_list.append(f"{item.product.name} x{item.quantity}（单价¥{item.product.price:.2f}）")
                    product_info.append({
                        "name": item.product.name,
                        "quantity": item.quantity,
                        "price": item.product.price,
                        "subtotal": item.total_price
                    })
                order.total_price = sum(item.total_price for item in cart_items)
                order.save(update_fields=['total_price'])
            else:
                messages.error(request, "订单信息异常，无法确认")
                return redirect('cart_list')
        else:
            messages.error(request, "订单描述信息为空，无法确认")
            return redirect('cart_list')

    else:
        messages.error(request, "参数错误，请重新操作")
        return redirect('product_list')

    # GET 请求：获取用户地址
    if request.method == "GET":
        user_addresses = Address.objects.filter(user=request.user)
        return render(request, 'my_app/order_create.html', {
            'product': product,
            'order': order,
            'user_addresses': user_addresses,
            'desc_list': desc_list,
            'product_info': product_info,
            'total_price': order.total_price if order else (product.price if product else 0)
        })

    # POST 请求：确认订单
    try:
        with transaction.atomic():
            # 处理地址
            address_id = request.POST.get("address_id")
            if address_id:
                addr = get_object_or_404(Address, id=address_id, user=request.user)
            else:
                receiver = request.POST.get("new_addr_receiver", "").strip()
                phone = request.POST.get("new_addr_phone", "").strip()
                province = request.POST.get("new_addr_province", "").strip()
                city = request.POST.get("new_addr_city", "").strip()
                district = request.POST.get("new_addr_district", "").strip()
                detail_address = request.POST.get("new_addr_detail", "").strip()

                if not all([receiver, phone, province, city, district, detail_address]):
                    raise ValueError("请填写完整的收货地址信息")
                if not re.match(r'^1[3-9]\d{9}$', phone):
                    raise ValueError("请输入有效的手机号")

                addr = Address.objects.create(
                    user=request.user,
                    receiver=receiver,
                    phone=phone,
                    province=province,
                    city=city,
                    district=district,
                    detail_address=detail_address,
                    is_default=not Address.objects.filter(user=request.user).exists()
                )

            address_snapshot = f"{addr.receiver}（{addr.phone}）：{addr.province}{addr.city}{addr.district}{addr.detail_address}"

            # 单商品订单处理
            if product:
                quantity = int(request.POST.get('quantity', 1))
                if quantity < 1 or quantity > product.stock:
                    raise ValueError(f"购买数量无效（当前库存：{product.stock} 件）")

                # 1. 创建订单（仅包含订单自身字段）
                final_order = Order.objects.create(
                    user=request.user,
                    address=addr,  # 关联地址实例
                    total_price=product.price * quantity,
                    address_snapshot=address_snapshot,
                    receiver=addr.receiver,  # 从地址中获取
                    phone=addr.phone,        # 从地址中获取
                    status='pending',
                    expire_time=timezone.now() + timezone.timedelta(minutes=15)
                )
                # 2. 创建订单商品关联（通过 OrderItem）
                OrderItem.objects.create(
                    order=final_order,
                    product=product,
                    quantity=quantity,
                    price=product.price
                )

                # 扣减库存
                product.stock -= quantity
                product.save(update_fields=['stock'])

            # 多商品订单处理
            else:
                if not order.cart_ids:
                    raise ValueError("订单信息异常，无法确认")

                cart_items = CartItem.objects.filter(id__in=order.cart_ids, user=request.user)
                if not cart_items.exists():
                    raise ValueError("购物车商品已变更，请重新结算")

                for item in cart_items:
                    if item.quantity > item.product.stock:
                        raise ValueError(f"商品『{item.product.name}』库存不足（剩余 {item.product.stock} 件）")

                # 更新订单信息
                order.address = addr
                order.address_snapshot = address_snapshot
                order.receiver = addr.receiver
                order.phone = addr.phone
                order.status = 'pending'
                if "|cart_ids=" in order.description:
                    order.description = order.description.split("|cart_ids=")[0]
                order.save(update_fields=['address', 'address_snapshot', 'receiver', 'phone', 'description', 'status'])
                final_order = order

                # 扣减库存 + 清空购物车
                for item in cart_items:
                    item.product.stock -= item.quantity
                    item.product.save(update_fields=['stock'])
                cart_items.delete()

        return redirect('order_pay', order_id=final_order.id)

    except ValueError as e:
        messages.error(request, str(e))
    except Exception as e:
        logger.exception("订单创建失败")
        messages.error(request, f"订单确认失败：{str(e)[:50]}")

    # 出错跳转
    if product:
        return redirect('order_create_single', product_id=product_id)
    else:
        return redirect('order_create_multi', order_id=order_id)

@admin_required  # 新增装饰器
@login_required
def order_ship(request, order_id):
    """
    商家发货时更新物流单号（仅订单创建者或管理员可操作）
    GET: 显示填写物流单号的表单（可选，若需单独页面）
    POST: 保存物流单号并更新订单状态
    """

    # 获取订单（仅允许操作自己的已支付订单）
    order = get_object_or_404(
        Order,
        id=order_id,
        user=request.user,  # 限制只能操作自己的订单
        status='paid'  # 仅已支付订单可发货
    )

    if request.method == 'POST':
        logistics_no = request.POST.get('logistics_no', '').strip()
        if not logistics_no:
            messages.error(request, "请填写物流单号")
            return redirect('order_ship', order_id=order.id)  # 若有单独表单页，这里跳表单页；否则跳详情页

        # 更新订单物流信息
        order.logistics_no = logistics_no
        order.save(update_fields=['logistics_no', 'updated_at'])  # 仅更新需要的字段
        messages.success(request, f"订单已发货，物流单号：{logistics_no}")
        return redirect('order_detail', order_id=order.id)  # 跳回订单详情页

    # 若需要单独的发货表单页，可添加 GET 逻辑（返回一个填写物流单号的表单）
    # 否则可省略 GET 处理，直接在订单详情页添加发货表单
    return render(request, 'my_app/order_ship.html', {'order': order})


import uuid
from urllib.parse import urlencode
from django.urls import reverse


@login_required
def order_pay(request, order_id=None, product_id=None):
    """
    支付订单视图：
    - 如果传了 order_id，则支付已有订单
    - 如果传了 product_id，则创建订单再支付（立即下单）
    """
    # 优先从查询参数获取（兼容URL参数传递）
    product_id = product_id or request.GET.get('product_id')
    order_id = order_id or request.GET.get('order_id')

    # 校验参数（至少有一个参数）
    if not product_id and not order_id:
        messages.error(request, "缺少订单或商品信息")
        return redirect('product_list')

    # 初始化订单变量
    order = None

    # 如果传了 product_id，则创建订单（立即购买）
    if product_id and not order_id:
        product = get_object_or_404(Product, id=product_id)

        if product.stock < 1:
            messages.error(request, "库存不足，无法下单")
            return redirect('product_list')

        # 校验用户是否有默认地址
        default_address = Address.objects.filter(user=request.user, is_default=True).first()
        if not default_address:
            # 引导用户添加地址，添加后自动返回支付
            pay_url = reverse('order_pay')  # 支付视图的URL名称
            query_params = {'product_id': product_id}
            next_url = f"{pay_url}?{urlencode(query_params)}"  # 编码后的回调URL
            # 跳转地址添加页（带next参数）
            address_add_url = f"{reverse('address_create')}?{urlencode({'next': next_url})}"
            messages.warning(request, "请先添加默认收货地址再下单")
            return redirect(address_add_url)

        # 生成唯一out_trade_no（提前生成，用于订单创建）
        timestamp = timezone.now().strftime('%Y%m%d%H%M%S')
        random_str = uuid.uuid4().hex[:8].upper()
        user_suffix = str(request.user.id % 1000).zfill(3)
        out_trade_no = f"ORD{timestamp}{random_str}{user_suffix}"

        with transaction.atomic():
            # 创建订单时关联默认地址和唯一订单号
            order = Order.objects.create(
                user=request.user,
                total_price=product.price,
                status='pending',
                expire_time=timezone.now() + timezone.timedelta(minutes=30),
                address=default_address,
                address_snapshot=str(default_address),
                receiver=default_address.receiver,
                phone=default_address.phone,
                description=f"{product.name} × 1",
                order_number=out_trade_no  # 存储唯一订单号到order_number
            )
            # 创建订单商品关联
            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=1,
                price=product.price
            )
            product.stock -= 1
            product.save()

        order_id = order.id
        logger.info(f"立即下单 - 创建订单ID: {order_id}, 订单号: {out_trade_no}, 用户: {request.user.username}")

    else:
        order = get_object_or_404(Order, id=order_id, user=request.user)
        # 已有订单使用数据库中存储的order_number作为out_trade_no
        out_trade_no = order.order_number
        logger.info(f"支付请求 - 订单ID: {order_id}, 订单号: {out_trade_no}, 用户: {request.user.username}")

    # 检查是否过期
    if order.expire_time and timezone.now() > order.expire_time:
        order.status = 'expired'
        order.save(update_fields=['status'])
        messages.warning(request, "订单已过期。")
        return render(request, 'my_app/order_pay.html', {'order': order, 'error': '订单已过期'})

    # 校验订单是否有关联地址
    if not order.address and not order.address_snapshot:
        messages.error(request, "订单未关联收货地址，请编辑订单补充地址")
        return redirect('order_detail', order_id=order.id)

    # 处理商品信息（传递给模板的结构化数据）
    order_items = OrderItem.objects.filter(order=order)
    product_info = []
    if order_items.exists():
        for item in order_items:
            product_info.append(f"{item.product.name} × {item.quantity}")
    else:
        # 从描述中提取商品信息（兼容旧数据）
        if order.description:
            desc_clean = order.description.split('|cart_ids=')[0]
            product_info = [item.strip() for item in desc_clean.split('，') if item.strip()]

    # 构建支付宝支付请求（使用正确的out_trade_no）
    alipay = get_alipay_client()
    payload = json.dumps({
        "out_trade_no": out_trade_no,  # 传递唯一订单号
        "user": request.user.username,
        "amount": f"{order.total_price:.2f}"
    })
    encrypted_passback = aes_encrypt(payload, ENCRYPT_KEY)

    try:
        # 定义subject变量
        subject = f"购买商品：{product_info[0]}" if product_info else "购物车订单"
        order_string = alipay.api_alipay_trade_page_pay(
            out_trade_no=out_trade_no,
            total_amount=f"{order.total_price:.2f}",
            subject=subject,
            return_url=request.build_absolute_uri('/my_app/pay/success/'),
            notify_url=request.build_absolute_uri('/my_app/pay/notify/'),
            passback_params=urllib.parse.quote(encrypted_passback)
        )
        pay_url = f"https://openapi-sandbox.dl.alipaydev.com/gateway.do?{order_string}"
        logger.info(f"支付链接：{pay_url}")

        # 写入交易日志
        TransactionLog.objects.create(
            user=request.user,
            order=order,
            transaction_type="payment",
            request_data=json.dumps({
                "out_trade_no": out_trade_no,
                "total_amount": f"{order.total_price:.2f}",
                "subject": subject
            }, ensure_ascii=False, indent=2),
            response_data=json.dumps({"pay_url": pay_url}, ensure_ascii=False, indent=2),
            status="success"
        )

        return redirect(pay_url)

    except Exception as e:
        logger.error("支付链接生成异常", exc_info=True)
        order.status = 'failed'
        order.save(update_fields=['status'])
        TransactionLog.objects.create(
            user=request.user,
            order=order,
            transaction_type="payment",
            status="failed",
            error_message=str(e)[:200]
        )
        messages.error(request, f"生成支付链接时出错：{str(e)[:50]}")
        return redirect('order_history')



@csrf_exempt
def pay_success(request):
    """
    支付宝同步(用户返回页面) + 异步通知(服务器回调) 通用处理
    同时支持单商品订单和购物车合并订单
    """
    alipay = get_alipay_client()
    is_async = (request.method == 'POST')
    params = request.POST.dict() if is_async else request.GET.dict()
    logger.info(f"支付宝回调（异步={is_async}）: {params}")

    sign = params.pop('sign', None)

    try:
        verified = alipay.verify(params, sign) if sign else False
        trade_status = params.get('trade_status') or "TRADE_SUCCESS"
        trade_no = params.get('trade_no')

        # 获取系统订单号（解密 passback_params）
        passback = params.get('passback_params') or params.get('PASSBACK_PARAMS')
        if passback:
            try:
                decoded = urllib.parse.unquote(passback)
                biz = json.loads(aes_decrypt(decoded, ENCRYPT_KEY))
                out_trade_no = str(biz.get("order_id"))
            except Exception as e:
                logger.error(f"解密 passback_params 失败: {e}", exc_info=True)
                out_trade_no = params.get('out_trade_no')
        else:
            out_trade_no = params.get('out_trade_no')

        if not out_trade_no:
            logger.error("回调缺少订单号 out_trade_no")
            return HttpResponse("fail") if is_async else HttpResponseBadRequest("缺少订单号")

        # 获取订单
        try:
            order = Order.objects.get(order_number=out_trade_no, user=request.user)
        except Order.DoesNotExist:
            logger.error(f"找不到订单（order_number={out_trade_no}）")
            TransactionLog.objects.create(
                user=request.user if request.user.is_authenticated else None,
                order=None,
                transaction_type="notify" if is_async else "return",
                status="failed",
                error_message=f"订单不存在",
                request_data=params
            )
            return HttpResponse("fail") if is_async else render(request, 'my_app/order_error.html',
                                                                {'message': '订单不存在'})
        except Exception as e:
            logger.error(f"订单查询异常: {e}", exc_info=True)
            TransactionLog.objects.create(
                user=request.user if request.user.is_authenticated else None,
                order=None,
                transaction_type="notify" if is_async else "return",
                status="error",
                error_message=str(e),
                request_data=params
            )
            return HttpResponse("fail") if is_async else render(request, 'my_app/order_error.html',
                                                                {'message': '订单查询异常'})

        # 成功回调处理
        if verified and trade_status in ['TRADE_SUCCESS', 'TRADE_FINISHED']:
            with transaction.atomic():
                if order.status != 'paid':
                    order.status = 'paid'
                    order.paid_at = timezone.now()
                    order.fail_reason = None
                    if trade_no:
                        order.trade_no = trade_no
                        logger.info(f"保存 trade_no={trade_no} 到订单 {order.id}")
                    order.save(update_fields=['status', 'paid_at', 'fail_reason', 'trade_no'])
                logger.info(f"订单 {order.id} 标记为已支付 (trade_no={trade_no})")

            TransactionLog.objects.create(
                user=order.user,
                order=order,
                transaction_type="notify" if is_async else "return",
                status="success",
                request_data=params,
                response_data={'verified': verified, 'trade_no': trade_no, 'trade_status': trade_status},
                error_message=None
            )

            # ✅ 从 OrderItem 提取商品信息（修复核心逻辑）
            order_items = OrderItem.objects.filter(order=order)
            order_summary = []
            total_price = 0
            if order_items.exists():
                for item in order_items:
                    order_summary.append({
                        "name": item.product.name,
                        "quantity": item.quantity,
                        "price": item.price,
                        "subtotal": item.price * item.quantity
                    })
                    total_price += item.price * item.quantity
            else:
                # 兼容历史数据（若存在描述字段）
                if order.description:
                    desc_part = order.description.split("|cart_ids=")[0] if "|cart_ids=" in order.description else order.description
                    for item in desc_part.split("，"):
                        if "x" in item:
                            name_part, qty_part = item.split("x", 1)
                            name = name_part.strip()
                            try:
                                qty = int(qty_part.strip())
                                product = Product.objects.get(name=name)
                                price = product.price
                                subtotal = price * qty
                                order_summary.append({
                                    "name": name,
                                    "quantity": qty,
                                    "price": price,
                                    "subtotal": subtotal
                                })
                                total_price += subtotal
                            except (ValueError, Product.DoesNotExist):
                                order_summary.append({
                                    "name": name,
                                    "quantity": qty_part.strip() if qty_part else "-",
                                    "price": "-",
                                    "subtotal": "-"
                                })
                total_price = order.total_price or total_price

            context = {
                "success": True,
                "message": "支付成功！",
                "order": order,
                "order_summary": order_summary,
                "total_price": total_price,
                "trade_no": trade_no,
                "total_amount": params.get("total_amount"),
            }

            messages.success(request, "支付成功！感谢您的购买 🎉")
            return HttpResponse("success") if is_async else render(request, "my_app/pay_success.html", context)

        else:
            reason = f"签名验证: {verified}, trade_status: {trade_status}"
            logger.warning(reason)

            if order.status == 'paying':
                order.status = 'failed'
                order.fail_reason = reason[:200]
                order.save(update_fields=['status', 'fail_reason'])

            TransactionLog.objects.create(
                user=order.user,
                order=order,
                transaction_type="notify" if is_async else "return",
                status="failed",
                error_message=reason,
                request_data=params
            )

            context = {
                "success": False,
                "message": "支付验证失败",
                "order": order
            }
            return HttpResponse("fail") if is_async else render(request, "my_app/pay_success.html", context)

    except Exception as e:
        logger.error("支付回调处理异常", exc_info=True)
        TransactionLog.objects.create(
            user=request.user if request.user.is_authenticated else None,
            order=None,
            transaction_type="notify" if request.method == 'POST' else "return",
            status="error",
            error_message=str(e),
            request_data=params
        )
        return HttpResponse("fail") if is_async else render(request, 'my_app/order_error.html', {'message': '支付回调处理异常'})


from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from .models import Order


@login_required
def order_detail(request, order_id):
    order = get_object_or_404(Order, id=order_id, user=request.user)

    # 1. 从 OrderItem 获取商品信息（统一单/多商品逻辑）
    product_info = []
    # 直接查询关联的 OrderItem
    order_items = order.items.all()  # 利用 related_name="items"

    if order_items.exists():
        # 从 OrderItem 提取商品信息
        for item in order_items:
            product_info.append({
                "name": item.product.name,
                "quantity": item.quantity,
                "price": item.price,  # 下单时的单价
                "subtotal": item.total_price  # 利用 OrderItem 的 total_price 属性
            })
        # 订单总价从 Order 模型获取（更准确）
        total_amount = order.total_price
    else:
        # 兼容无 OrderItem 的旧订单（从 description 解析）
        if order.description:
            desc_items = [item.strip() for item in order.description.split('，') if item.strip()]
            for desc in desc_items:
                if "x" in desc:
                    name_part, qty_part = desc.split("x", 1)
                    name = name_part.strip()
                    try:
                        qty = int(qty_part.strip())
                    except (ValueError, TypeError):
                        qty = "-"
                    product_info.append({
                        "name": name,
                        "quantity": qty,
                        "price": "-",
                        "subtotal": "-"
                    })
                else:
                    product_info.append({
                        "name": desc,
                        "quantity": "-",
                        "price": "-",
                        "subtotal": "-"
                    })
        total_amount = order.total_price or 0

    # 2. 计算剩余支付时间（保持不变）
    is_expired = False
    remaining_seconds = 0
    if order.status in ['pending', 'paying', 'failed'] and order.expire_time:
        now = timezone.now()
        time_diff = order.expire_time - now
        remaining_seconds = int(time_diff.total_seconds())

        if remaining_seconds <= 0:
            remaining_seconds = 0
            is_expired = True
            if order.status != 'expired':
                order.status = 'expired'
                order.save(update_fields=['status'])

    # 3. 准备上下文
    context = {
        "order": order,
        "product_info": product_info,  # 模板直接使用这个列表
        "total_amount": total_amount,
        "remaining_seconds": remaining_seconds,
        "is_expired": is_expired,
    }
    return render(request, 'my_app/order_detail.html', context)





@login_required
def order_history(request):
    status_filter = request.GET.get('status', '')  # 按状态筛选
    search_query = request.GET.get('search', '')  # 按商品名搜索

    # 1. 权限控制：管理员查看所有订单，普通用户仅查看自己的订单
    if request.user.is_admin:
        # 核心修改1：删除 select_related("product")（Order模型无该外键）
        orders = Order.objects.filter(
            status__in=['pending', 'paying', 'paid', 'expired', 'cancelled', 'refunded', 'failed']
        ).prefetch_related("items").order_by("-created_at")  # 仅保留多商品明细关联
    else:
        # 核心修改1：同上，删除 select_related("product")
        orders = Order.objects.filter(
            user=request.user,
            status__in=['pending', 'paying', 'paid', 'expired', 'cancelled', 'refunded', 'failed']
        ).prefetch_related("items").order_by("-created_at")  # 仅保留多商品明细关联

    # 2. 状态筛选（支持所有合法状态）
    if status_filter and status_filter in dict(Order.STATUS_CHOICES):
        orders = orders.filter(status=status_filter)

    # 3. 搜索功能：删除单商品搜索条件（无product外键），保留多商品搜索
    if search_query:
        orders = orders.filter(
            # 核心修改2：删除 Q(product__name__icontains=search_query)（无效字段）
            Q(description__icontains=search_query) |    # 订单描述
            Q(items__product__name__icontains=search_query)  # 多商品明细（从OrderItem关联商品）
        ).distinct()  # 去重避免多商品订单重复

    order_list = []
    now = timezone.now()

    for order in orders:
        remaining_seconds = None
        is_expired = False

        # 4. 处理订单过期逻辑：删除order.product相关库存恢复（无该字段）
        if not request.user.is_admin:  # 管理员不自动修改订单状态
            if order.status in ['pending', 'paying', 'failed'] and order.expire_time:
                if now > order.expire_time and order.status != 'expired':
                    with transaction.atomic():
                        order.status = 'expired'
                        order.save(update_fields=['status'])
                        # 核心修改3：删除单商品库存恢复（无order.product和order.quantity字段）
                        # 统一从OrderItem明细恢复库存（适配多商品）
                        for item in order.items.all():
                            item.product.stock += item.quantity
                            item.product.save(update_fields=['stock'])
                # 计算剩余支付时间
                if order.status != 'expired':
                    remaining_seconds = int((order.expire_time - now).total_seconds())
                is_expired = (order.status == 'expired')

        # 5. 统一计算订单信息：删除order.product相关逻辑（无该字段）
        total_amount = order.total_price  # 优先使用订单表的总价字段
        product_names = []

        # 核心修改4：统一从OrderItem明细获取商品信息（不再区分单/多商品）
        for item in order.items.all():
            product_names.append(f"{item.product.name} x{item.quantity}")
        # 若总价未记录，从明细兜底计算
        if not total_amount:
            total_amount = sum(item.total_price for item in order.items.all())

        # 6. 处理描述信息（保持不变）
        description_items = []
        if order.description:
            desc_clean = order.description.split("|cart_ids=")[0] if "|cart_ids=" in order.description else order.description
            description_items = [desc.strip() for desc in desc_clean.split(",") if desc.strip()]

        order_list.append({
            'order': order,
            'product_names': product_names,  # 多商品显示多个名称
            'total_amount': total_amount,
            'remaining_seconds': remaining_seconds,
            'is_expired': is_expired,
            'description_items': description_items,
            'address': order.address_snapshot,
            'is_admin': request.user.is_admin  # 传递管理员标识给模板
        })

    # 7. 状态筛选参数（保持不变）
    context = {
        'order_list': order_list,
        'status_filter': status_filter,
        'search_query': search_query,
        'status_pending': status_filter == 'pending',
        'status_paid': status_filter == 'paid',
        'status_cancelled': status_filter == 'cancelled',
        'status_expired': status_filter == 'expired',
        'status_refunded': status_filter == 'refunded',
        'is_admin': request.user.is_admin
    }

    return render(request, 'my_app/order_history.html', context)


@login_required
def cancel_order(request, order_id):
    order = get_object_or_404(Order, id=order_id, user=request.user)

    if order.status != 'pending':
        messages.warning(request, "只有待支付的订单可以取消 ⚠️")
        return redirect('order_history')

    try:
        with transaction.atomic():
            # 1. 更新订单状态为已取消
            order.status = 'cancelled'
            order.save(update_fields=['status'])

            # 2. 通过 OrderItem 明细恢复库存（统一处理单/多商品订单）
            # 从订单关联的明细中获取所有商品
            order_items = order.items.all()  # 利用 related_name="items" 反向查询

            if order_items.exists():
                # 遍历明细恢复库存
                for item in order_items:
                    item.product.stock += item.quantity  # 恢复对应数量
                    item.product.save(update_fields=['stock'])
                messages.success(request, f"订单 {order.id} 已取消，库存已恢复 ✅")
            else:
                # 极端情况：无明细记录（仅旧订单可能出现）
                messages.success(request, f"订单 {order.id} 已取消，未找到商品明细，库存未恢复")

    except Exception as e:
        messages.error(request, f"取消订单失败：{str(e)}")

    return redirect('order_history')


@login_required
def delete_order(request, order_id):
    """删除单个订单（确保ID正确显示）"""
    # 先获取订单对象
    order = get_object_or_404(Order, id=order_id, user=request.user)

    if order.status == 'pending':
        messages.warning(request, "待支付订单不能直接删除，请先取消订单 ⚠️")
        return redirect('order_history')

    if request.method == "POST":
        # 关键：在删除前保存订单ID
        deleted_order_id = order.id  # 提前存储ID，避免删除后无法获取
        order.delete()
        # 提示信息中使用保存的ID
        messages.success(request, f"订单 {deleted_order_id} 已删除 🗑️")
    return redirect('order_history')


@login_required
def bulk_delete_orders(request):
    """批量删除订单（过滤待支付状态）"""
    if request.method == "POST":
        order_ids = request.POST.getlist("order_ids", [])

        if not order_ids:
            messages.warning(request, "请先勾选需要删除的订单 ❗")
            return redirect('order_history')

        # 过滤当前用户的订单，并拆分“待支付”和“可删除”订单
        all_orders = Order.objects.filter(id__in=order_ids, user=request.user)
        pending_orders = all_orders.filter(status='pending')  # 待支付订单
        deletable_orders = all_orders.exclude(status='pending')  # 可删除订单

        # 提示待支付订单不可删除
        if pending_orders.exists():
            pending_ids = [str(order.id) for order in pending_orders]
            messages.warning(
                request,
                f"以下待支付订单需先取消，无法直接删除：{','.join(pending_ids)} ⚠️"
            )

        # 执行可删除订单的删除
        if deletable_orders.exists():
            deleted_ids = [str(order.id) for order in deletable_orders]
            deletable_orders.delete()
            messages.success(request, f"已成功删除 {len(deleted_ids)} 个订单：{','.join(deleted_ids)} 🗑️")
        else:
            messages.info(request, "所有选中订单均为待支付状态，无订单被删除")

    return redirect('order_history')


from django.conf import settings

from django.urls import reverse  # 需在文件顶部导入 reverse


@login_required
def order_refund(request, order_id):
    """
    用户申请退款视图（修复金额计算逻辑和支付宝参数）
    """
    order = get_object_or_404(Order, id=order_id, user=request.user)

    # 计算退款金额（核心修复）
    try:
        # 优先从 OrderItem 明细计算（最准确，符合模型设计）
        item_sum = sum(item.total_price for item in order.items.all())
        if item_sum > 0:
            total_amount = float(item_sum)
        else:
            # 兼容旧数据：若没有订单项，使用订单总金额（确保已正确存储）
            total_amount = float(order.total_price or 0)

        # 强制校验金额有效性
        if total_amount <= 0:
            raise ValueError(f"计算后金额为 {total_amount}，不符合退款要求")

        logger.info(
            f"订单 {order.id} 退款金额计算成功：{total_amount} 元（明细总和：{item_sum}，订单总金额：{order.total_price}）")
    except Exception as e:
        logger.error(f"订单 {order.id} 退款金额计算失败：{str(e)}")
        total_amount = 0.0

    # 金额异常拦截
    if total_amount <= 0:
        messages.error(request, "退款金额异常，无法退款（可能因订单数据不完整）")
        return redirect('order_detail', order_id=order.id)

    refund_amount_str = "{:.2f}".format(total_amount)

    # 订单状态校验增强
    valid_status = ['paid', 'shipped']  # 已支付/已发货均可申请退款
    if order.status not in valid_status:
        current_status = dict(Order.STATUS_CHOICES).get(order.status, order.status)
        messages.warning(request, f"仅「已支付」或「已发货」订单可申请退款，当前订单状态：{current_status}")
        return redirect('order_detail', order_id=order.id)

    alipay = get_alipay_client()  # 假设此函数已正确实现

    if request.method == 'POST':
        try:
            # 获取退款原因
            refund_reason_type = request.POST.get("refund_reason_type", "other")
            refund_reason_detail = request.POST.get("refund_reason_detail", "").strip()
            full_refund_reason = f"{refund_reason_type}：{refund_reason_detail}".strip("：")

            # 调用支付宝退款接口（修复 out_trade_no 参数）
            result = alipay.api_alipay_trade_refund(
                out_trade_no=order.order_number,  # 关键修复：使用订单号而非ID
                refund_amount=refund_amount_str,
                refund_reason=full_refund_reason
            )

            # 记录交易日志
            TransactionLog.objects.create(
                user=request.user,
                order=order,
                transaction_type="refund",
                request_data=json.dumps({
                    "out_trade_no": order.order_number,  # 同步修改日志中的订单号
                    "refund_amount": refund_amount_str,
                    "refund_reason": full_refund_reason,
                    "refund_reason_type": refund_reason_type,
                    "refund_reason_detail": refund_reason_detail
                }, ensure_ascii=False, indent=2),
                response_data=json.dumps(result, ensure_ascii=False, indent=2),
                status="success" if result.get("code") == "10000" else "failed",
                error_message=None if result.get("code") == "10000" else result.get("sub_msg", "未知错误")
            )

            # 退款成功处理
            if result.get("code") == "10000":
                with transaction.atomic():
                    # 更新订单状态
                    order.status = 'refunded'
                    order.refunded_at = timezone.now()
                    order.refund_reason = full_refund_reason
                    order.save(update_fields=['status', 'refunded_at', 'refund_reason'])

                    # 恢复库存（通过订单项确保准确性）
                    for item in order.items.all():
                        item.product.stock += item.quantity
                        item.product.save(update_fields=['stock'])
                        logger.info(
                            f"商品 {item.product.id} 库存恢复 {item.quantity} 件（原库存：{item.product.stock - item.quantity} → 新库存：{item.product.stock}）")

                messages.success(request, f"退款成功！金额 ¥{refund_amount_str} 已发起，将原路返回支付账户")
                return redirect('order_detail', order_id=order.id)

            else:
                error_msg = result.get("sub_msg", "未知错误")
                messages.error(request, f"退款失败：{error_msg}（支付宝返回码：{result.get('code')}）")
                logger.warning(f"订单 {order.id} 退款失败：{error_msg}（返回码：{result.get('code')}）")

        except Exception as e:
            logger.exception(f"订单 {order.id} 退款接口调用异常")
            TransactionLog.objects.create(
                user=request.user,
                order=order,
                transaction_type="refund",
                status="failed",
                error_message=str(e)[:200],
                request_data=json.dumps({
                    "out_trade_no": order.order_number,
                    "refund_amount": refund_amount_str
                }, ensure_ascii=False)
            )
            messages.error(request, f"退款接口调用异常：{str(e)[:50]}")

        return redirect('order_detail', order_id=order.id)

    # GET请求：构建商品信息（仅从订单项获取，符合模型设计）
    product_info = []
    for item in order.items.all():
        product_info.append({
            'name': item.product.name,
            'quantity': item.quantity,
            'price': item.price,  # 下单时的单价（固定不变）
            'subtotal': item.total_price
        })

    return render(request, 'my_app/order_refund_confirm.html', {
        'order': order,
        'total_amount': total_amount,
        'product_info': product_info
    })


@login_required
def cart_list(request):
    cart_items = CartItem.objects.filter(user=request.user).select_related("product")
    total_price = sum(item.total_price for item in cart_items)
    total_quantity = sum(item.quantity for item in cart_items)
    return render(request, 'my_app/cart_list.html', {'cart_items': cart_items, 'total_price': total_price, 'total_quantity': total_quantity})

from django.http import JsonResponse  # 新增

@login_required
def add_to_cart(request, product_id):
    """
    将商品加入购物车（不生成订单，不扣库存）
    如果该商品已在购物车中，则数量累加
    """
    product = get_object_or_404(Product, id=product_id)
    # 新增：先检查商品是否有库存（避免无库存时仍能加入购物车）
    if product.stock <= 0:
        return JsonResponse({
            'success': False,
            'message': f'商品《{product.name}》已售罄，无法加入购物车 ❌'
        })

    if request.method == "POST":
        try:
            quantity = int(request.POST.get("quantity", 1))
        except ValueError:
            # 前端已限制输入为数字，这里作为兜底
            return JsonResponse({
                'success': False,
                'message': "请输入有效的购买数量 ❌"
            })

        if quantity < 1:
            return JsonResponse({
                'success': False,
                'message': "购买数量不能小于 1 ❌"
            })

        # 获取购物车记录
        cart_item, created = CartItem.objects.get_or_create(user=request.user, product=product)

        if created:
            # 新增记录时直接设置数量（不超过库存）
            cart_item.quantity = min(quantity, product.stock)
            cart_item.save()
            message = f'商品《{product.name}》已加入购物车（当前数量：{cart_item.quantity}）✅'

        else:
            # 已存在记录时累加数量
            new_quantity = cart_item.quantity + quantity
            if new_quantity > product.stock:
                cart_item.quantity = product.stock
                message = f'商品《{product.name}》购物车数量已达上限（最多 {product.stock} 件）⚠️'
            else:
                cart_item.quantity = new_quantity
                message = f'商品《{product.name}》购物车数量已更新（当前数量：{cart_item.quantity}）✅'

            cart_item.save()

        # 新增：返回购物车总数量（前端可更新导航栏购物车图标数量）
        total_quantity = sum(item.quantity for item in CartItem.objects.filter(user=request.user))
        return JsonResponse({
            'success': True,
            'message': message,
            'total_quantity': total_quantity  # 新增：总数量
        })

    # 非POST请求（如GET）返回错误
    return JsonResponse({
        'success': False,
        'message': "无效请求方式 ❌"
    })





@login_required
def update_cart_quantity(request, cart_item_id):
    cart_item = get_object_or_404(CartItem, id=cart_item_id, user=request.user)
    product_stock = cart_item.product.stock

    if request.method == "POST":
        action = request.POST.get("action")
        new_quantity = cart_item.quantity

        try:
            # 处理加减按钮
            if action == "increase":
                if new_quantity < product_stock:
                    new_quantity += 1
                else:
                    messages.warning(request, f"库存不足，最多只能购买 {product_stock} 件 ⚠️")
            elif action == "decrease":
                if new_quantity > 1:
                    new_quantity -= 1
                else:
                    messages.warning(request, "数量不能小于 1 ❌")
            # 处理输入框直接修改
            else:
                input_quantity = int(request.POST.get("quantity", cart_item.quantity))
                if input_quantity < 1:
                    messages.error(request, "数量不能小于 1 ❌")
                    return redirect("cart_list")
                if input_quantity > product_stock:
                    messages.warning(request, f"库存不足，最多只能购买 {product_stock} 件 ⚠️")
                    input_quantity = product_stock
                new_quantity = input_quantity

            # 更新数量
            if new_quantity != cart_item.quantity:
                cart_item.quantity = new_quantity
                cart_item.save()
                messages.success(request, f"『{cart_item.product.name}』数量已更新为 {new_quantity} ✅")

        except ValueError:
            messages.error(request, "请输入有效数量 ❌")

    # 无论成功失败，都返回购物车页面（同步刷新）
    return redirect("cart_list")



@login_required
def delete_cart_item(request, cart_item_id):
    """
    删除购物车商品
    """
    cart_item = get_object_or_404(CartItem, id=cart_item_id, user=request.user)

    if request.method == "POST":
        product_name = cart_item.product.name
        cart_item.delete()
        messages.info(request, f"『{product_name}』已从购物车移除 🗑️")

    return redirect("cart_list")


@login_required
def cart_checkout(request):
    """
    购物车结算入口：
    1. 检查购物车商品库存
    2. 创建待确认的合并订单（暂不扣库存）
    3. 跳转至 order_create 确认页
    """
    selected_ids = request.POST.get("selected_item_ids", "")
    if selected_ids:
        cart_items = CartItem.objects.filter(
            id__in=selected_ids.split(","),
            user=request.user
        ).select_related("product")
    else:
        cart_items = CartItem.objects.filter(user=request.user).select_related("product")

    if not cart_items.exists():
        messages.warning(request, "请选择要结算的商品 ⚠️")
        return redirect("cart_list")

    try:
        total_price = 0
        summary_list = []
        cart_ids = []
        for item in cart_items:
            cart_ids.append(str(item.id))
            if item.quantity > item.product.stock:
                raise ValueError(f"商品『{item.product.name}』库存不足（剩余 {item.product.stock} 件）")

            total_price += item.total_price
            summary_list.append(f"{item.product.name} x{item.quantity}")

        # 确保 description 字段有值
        description = "，".join(summary_list)[:200] + f"|cart_ids={','.join(cart_ids)}"
        if len(description) > 255:
            description = description[:255]

        # 创建订单
        order = Order.objects.create(
            user=request.user,
            total_price=total_price,
            description=description,  # 直接使用处理后的 description
            status='pending_confirm',
            expire_time=timezone.now() + timezone.timedelta(minutes=15),
            extra_data={"cart_ids": cart_ids}
        )

        messages.success(request, "请确认订单信息和收货地址")
        return redirect("order_create_multi", order_id=order.id)

    except ValueError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, f"结算异常：{str(e)}")

    return redirect("cart_list")

@login_required
def cart_count(request):
    """返回当前用户购物车商品总数量（供前端更新导航栏）"""
    total_quantity = sum(item.quantity for item in CartItem.objects.filter(user=request.user))
    return JsonResponse({'total_quantity': total_quantity})

@login_required
def clear_cart(request):
    """清空当前用户的购物车"""
    # 删除当前用户的所有购物车项
    CartItem.objects.filter(user=request.user).delete()
    messages.success(request, "购物车已清空 🗑️")
    return redirect('cart_list')  # 重定向回购物车列表页



@login_required
def profile(request):
    # 原有变量：保留并复用（无需删除）
    paid_orders_count = Order.objects.filter(user=request.user, status='paid').count()
    pending_orders_count = Order.objects.filter(user=request.user, status__in=['pending', 'paying', 'failed']).count()
    all_orders_count = Order.objects.filter(user=request.user).count()

    # -------------------------- 新增：补充2类统计变量 --------------------------
    # 1. 已退款订单数量（用于前端“已退款”入口显示）
    refunded_orders_count = Order.objects.filter(user=request.user, status='refunded').count()
    # 2. 购物车商品数量（用于前端购物车入口显示“X件”提示）
    # 注意：需确保导入 CartItem 模型（from .models import CartItem）
    cart_item_count = CartItem.objects.filter(user=request.user).count()
    # --------------------------------------------------------------------------

    # -------------------------- 修改：更新模板变量传递列表 --------------------------
    return render(request, 'accounts/profile.html', {
        # 原有变量：保留
        'paid_orders_count': paid_orders_count,
        'pending_orders_count': pending_orders_count,
        'all_orders_count': all_orders_count,
        # 新增变量：添加到字典中，供前端调用
        'refunded_orders_count': refunded_orders_count,
        'cart_item_count': cart_item_count
    })



from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import render, redirect
from django.contrib import messages

# 删除原有的 UserCreationForm 版本，保留适配自定义 RegisterForm 的版本
def register(request):
    User = get_user_model()  # 动态获取自定义用户模型
    if request.method == 'POST':
        form = RegisterForm(request.POST)  # 使用自定义的 RegisterForm（含手机号验证）
        if form.is_valid():
            user = form.save()  # 保存用户（含手机号）
            # 自动创建用户 Profile 记录（避免后续报错）
            Profile.objects.get_or_create(user=user)
            messages.success(request, "注册成功，请登录")
            return redirect('login')
    else:
        form = RegisterForm()
    return render(request, 'registration/register.html', {'form': form})


from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django import forms
from .models import Profile

# 用户表单
class UserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']
        labels = {'first_name': '名字', 'last_name': '姓氏', 'email': '邮箱'}

# Profile表单
class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['bio', 'avatar']
        labels = {'bio': '个人简介', 'avatar': '头像'}


@login_required
def profile_edit(request):
    profile, created = Profile.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        # 新增：同时处理 User 基础信息和 Profile 扩展信息
        user_form = UserForm(request.POST, instance=request.user)
        profile_form = ProfileForm(request.POST, request.FILES, instance=profile)

        if user_form.is_valid() and profile_form.is_valid():
            user_form.save()  # 保存用户名、邮箱等基础信息
            profile_form.save()  # 保存头像、简介等扩展信息
            messages.success(request, "个人资料已更新")  # 新增提示
            return redirect('profile')
    else:
        user_form = UserForm(instance=request.user)
        profile_form = ProfileForm(instance=profile)

    return render(request, 'accounts/profile_edit.html', {
        'user_form': user_form,  # 传递给模板，用于编辑基础信息
        'form': profile_form  # 保持原有变量名，避免模板报错
    })

from .models import Address
from .forms import AddressForm  # 后面会创建这个表单

import json
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from .forms import AddressForm
from .models import Address
from .address_data import CITIES, DISTRICTS  # 导入地址数据


# 地址列表
@login_required
def address_list(request):
    addresses = Address.objects.filter(user=request.user)
    return render(request, 'my_app/address_list.html', {'addresses': addresses})


# 新增地址
@login_required
def address_create(request):
    next_url = request.GET.get('next', 'address_list')  # 获取回调URL，默认跳地址列表
    if request.method == 'POST':
        form = AddressForm(request.POST)
        if form.is_valid():
            address = form.save(commit=False)
            address.user = request.user  # 关联当前用户
            # 设置默认地址逻辑：如果是用户的第一个地址，自动设为默认
            if not Address.objects.filter(user=request.user).exists():
                address.is_default = True
            address.save()
            messages.success(request, "地址添加成功！")
            return redirect(next_url)  # 修复：跳回之前的支付页，而非固定地址列表
    else:
        form = AddressForm()

    context = {
        'form': form,
        'cities_json': json.dumps(CITIES),
        'districts_json': json.dumps(DISTRICTS),
    }
    return render(request, 'my_app/address_form.html', context)


# 编辑地址
@login_required
def address_edit(request, address_id):
    address = get_object_or_404(Address, id=address_id, user=request.user)
    if request.method == 'POST':
        # 处理“设为默认地址”请求
        if request.POST.get("set_default") == "1":
            Address.objects.filter(user=request.user, is_default=True).exclude(id=address_id).update(is_default=False)
            address.is_default = True
            address.save(update_fields=["is_default"])
            messages.success(request, "已设为默认收货地址！")
            return redirect('address_list')

        # 处理正常的地址编辑请求
        form = AddressForm(request.POST, instance=address)
        if form.is_valid():
            # 若表单包含is_default字段，同步默认地址逻辑
            if form.cleaned_data.get("is_default"):
                Address.objects.filter(user=request.user, is_default=True).exclude(id=address_id).update(
                    is_default=False)
            form.save()
            messages.success(request, "地址更新成功！")
            return redirect('address_list')
    else:
        form = AddressForm(instance=address)

    context = {
        'form': form,
        'address': address,
        'cities_json': json.dumps(CITIES),
        'districts_json': json.dumps(DISTRICTS),

    }
    return render(request, 'my_app/address_form.html', context)


# 删除地址
@login_required
def address_delete(request, address_id):
    address = get_object_or_404(Address, id=address_id, user=request.user)
    address.delete()
    messages.success(request, "地址已删除！")
    return redirect('address_list')
















