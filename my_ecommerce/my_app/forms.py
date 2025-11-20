# my_app/forms.py
from django import forms
from .models import Product,Address
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model  # 导入动态获取用户模型的工具
from django.core.validators import MinValueValidator

import re
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from .address_data import PROVINCES, CITIES, DISTRICTS #导入地址数据

User = get_user_model()  # 动态获取当前项目使用的用户模型

class BaseForm(forms.Form):
    """通用表单基类，封装常用验证逻辑"""

    @staticmethod
    def validate_phone(phone):
        """手机号通用验证方法"""
        if not re.match(r'^1[3-9]\d{9}$', phone):
            raise ValidationError(_('请输入有效的11位中国大陆手机号'))
        return phone

    @staticmethod
    def validate_email(email):
        """邮箱通用验证方法"""
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            raise ValidationError(_('请输入有效的邮箱地址'))
        return email

# 示例：后续新增表单可继承BaseForm
class ExampleForm(BaseForm):
    phone = forms.CharField()
    email = forms.EmailField()

    def clean_phone(self):
        return self.validate_phone(self.cleaned_data.get('phone'))

    def clean_email(self):
        return self.validate_email(self.cleaned_data.get('email'))

class ProductForm(forms.ModelForm):
    # 新增：价格范围限制（避免异常价格）
    price = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],  # 最低0.01元（避免免费商品漏洞）
        widget=forms.NumberInput(attrs={
            'step': '0.01',
            'placeholder': '请输入商品价格（单位：元）',
            'class': 'form-control'
        })
    )
    # 新增：库存限制（避免负库存）
    stock = forms.IntegerField(
        validators=[MinValueValidator(0)],
        widget=forms.NumberInput(attrs={
            'placeholder': '请输入商品库存数量',
            'class': 'form-control'
        }),
        help_text='库存为0时商品将自动下架'
    )
    # 新增：商品状态选择（便于快速切换上架/下架）
    is_active = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input'
        }),
        label='是否上架'
    )

    class Meta:
        model = Product
        fields = ["name", "price", "image", "description", "category", "stock", "is_active"]  # 新增is_active
        widgets = {
            'name': forms.TextInput(attrs={
                'placeholder': '请输入商品名称（不超过200字）',
                'class': 'form-control'
            }),
            'description': forms.Textarea(attrs={
                'rows': 5,
                'placeholder': '请输入商品详细描述',
                'class': 'form-control'
            }),
            'category': forms.Select(attrs={
                'class': 'form-control'
            }),
            'image': forms.FileInput(attrs={
                'class': 'form-control'
            })
        }

    # 新增：商品名称长度验证
    def clean_name(self):
        name = self.cleaned_data.get('name')
        if len(name.strip()) < 2:
            raise forms.ValidationError('商品名称过于简略，请至少输入2个字符')
        return name

    # 新增：图片格式与大小验证
    def clean_image(self):
        image = self.cleaned_data.get('image')
        if image:
            # 验证图片大小（不超过5MB）
            if image.size > 5 * 1024 * 1024:
                raise forms.ValidationError('图片文件过大，请选择5MB以内的图片')
            # 验证图片格式
            allowed_formats = ['image/jpeg', 'image/png', 'image/gif']
            if image.content_type not in allowed_formats:
                raise forms.ValidationError('请选择JPG、PNG或GIF格式的图片')
        return image


class RegisterForm(UserCreationForm):
    email = forms.EmailField(
        required=True,  # 改为必填（提升用户信息完整性）
        widget=forms.EmailInput(attrs={
            'placeholder': '请输入邮箱（用于接收通知）',
            'class': 'form-control'  # 统一样式类（便于前端适配）
        }),
        help_text='请输入有效的邮箱地址，如：example@xxx.com'
    )
    phone = forms.CharField(  # 新增：手机号字段（关联User模型的phone字段）
        required=True,
        max_length=11,
        min_length=11,
        widget=forms.TextInput(attrs={
            'placeholder': '请输入11位手机号',
            'class': 'form-control'
        }),
        help_text='请输入真实手机号，用于账号验证'
    )
    username = forms.CharField(
        widget=forms.TextInput(attrs={
            'placeholder': '请设置用户名（3-15位字符）',
            'class': 'form-control'
        }),
        min_length=3,
        max_length=15,
        help_text='用户名长度为3-15位，支持字母、数字和下划线'
    )

    class Meta:
        model = User  # 关联自定义用户模型
        fields = ("username", "email", "phone", "password1", "password2")  # 新增phone字段

    # 新增1：手机号格式验证
    def clean_phone(self):
        phone = self.cleaned_data.get('phone')
        # 验证手机号格式（仅支持中国大陆手机号）
        if not re.match(r'^1[3-9]\d{9}$', phone):
            raise forms.ValidationError('请输入有效的11位中国大陆手机号')
        # 验证手机号是否已被注册
        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError('该手机号已被注册，请更换其他手机号')
        return phone

    # 新增2：邮箱唯一性验证
    def clean_email(self):
        email = self.cleaned_data.get('email')
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError('该邮箱已被注册，请更换其他邮箱')
        return email

    # 新增3：保存时同步手机号到User模型
    def save(self, commit=True):
        user = super().save(commit=False)
        user.phone = self.cleaned_data.get('phone')  # 关联User模型的phone字段
        if commit:
            user.save()
        return user


class AddressForm(forms.ModelForm):
    province = forms.ChoiceField(
        choices=PROVINCES,
        widget=forms.Select(attrs={
            'class': 'form-control',
            'id': 'province-select'  # 用于JS联动
        }),
        required=True
    )
    # 城市和区县初始为空，通过__init__动态加载选项
    city = forms.ChoiceField(
        choices=[("", "请选择城市")],  # 初始空选项
        widget=forms.Select(attrs={
            'class': 'form-control',
            'id': 'city-select'
        }),
        required=True
    )
    district = forms.ChoiceField(
        choices=[("", "请选择区/县")],  # 初始空选项
        widget=forms.Select(attrs={
            'class': 'form-control',
            'id': 'district-select'
        }),
        required=True
    )

    class Meta:
        model = Address
        fields = ['receiver', 'phone', 'province', 'city', 'district', 'detail_address', 'is_default']
        widgets = {
            'receiver': forms.TextInput(attrs={
                'placeholder': '请输入收货人姓名',
                'class': 'form-control'
            }),
            'phone': forms.TextInput(attrs={
                'placeholder': '请输入收货人手机号',
                'class': 'form-control'
            }),
            'detail_address': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': '请输入详细地址，如：XX路XX号XX小区XX单元XX室',
                'class': 'form-control'
            }),
            'is_default': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            })
        }

    def __init__(self, *args, **kwargs):
        """动态加载城市和区县选项，确保前后端选项一致"""
        super().__init__(*args, **kwargs)

        # 处理所有请求类型（GET/POST）的选项加载
        # 1. 从POST数据或实例中获取选中的省份
        if self.data:  # POST请求时从提交数据中获取
            selected_province = self.data.get('province')
            selected_city = self.data.get('city')
        elif self.instance and self.instance.pk:  # 编辑时从实例中获取
            selected_province = self.instance.province
            selected_city = self.instance.city
        else:  # 新增GET请求时无选中值
            selected_province = None
            selected_city = None

        # 2. 动态加载城市选项
        if selected_province in CITIES:
            self.fields['city'].choices = [("", "请选择城市")] + CITIES[selected_province]

        # 3. 动态加载区县选项
        if selected_city in DISTRICTS:
            self.fields['district'].choices = [("", "请选择区/县")] + DISTRICTS[selected_city]

    # 手机号验证
    def clean_phone(self):
        phone = self.cleaned_data.get('phone')
        if not re.match(r'^1[3-9]\d{9}$', phone):
            raise forms.ValidationError('请输入有效的11位中国大陆手机号')
        return phone

    # 详细地址验证
    def clean_detail_address(self):
        detail_address = self.cleaned_data.get('detail_address')
        if len(detail_address.strip()) < 5:
            raise forms.ValidationError('详细地址过于简略，请补充门牌号、单元号等信息')
        return detail_address

    # 地址层级验证（确保选择的城市/区县属于正确的上级）
    def clean(self):
        cleaned_data = super().clean()
        province = cleaned_data.get('province')
        city = cleaned_data.get('city')
        district = cleaned_data.get('district')

        # 验证城市是否属于所选省份
        if province and city:
            valid_cities = [c[0] for c in CITIES.get(province, [])]
            if city not in valid_cities:
                self.add_error('city', '请选择有效的城市（该城市不属于所选省份）')

        # 验证区县是否属于所选城市
        if city and district:
            valid_districts = [d[0] for d in DISTRICTS.get(city, [])]
            if district not in valid_districts:
                self.add_error('district', '请选择有效的区/县（该区县不属于所选城市）')

        return cleaned_data
