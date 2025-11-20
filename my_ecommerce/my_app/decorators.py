# my_app/decorators.py
from django.contrib.auth.decorators import user_passes_test
from django.core.exceptions import PermissionDenied

def admin_required(view_func):
    # 仅允许 is_admin=True 的用户访问
    def wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.shortcuts import redirect
            return redirect('login')
        if not request.user.is_admin:
            raise PermissionDenied("您没有管理员权限，无法访问该页面！")
        return view_func(request, *args, **kwargs)
    return wrapped_view

