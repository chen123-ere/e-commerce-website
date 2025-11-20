# my_app/utils.py
import os
import base64
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from alipay import AliPay

APP_ID = "9021000156670869"  # 沙箱 appid（你的）
APP_NOTIFY_PATH = "/my_app/pay/notify/"
RETURN_PATH = "/my_app/pay/success/"

def get_alipay_client():
    """
    从 my_app/keys 中读取私钥、公钥并返回 AliPay 客户端实例（兼容旧版SDK，沙箱环境）
    """
    app_dir = os.path.dirname(os.path.abspath(__file__))
    keys_dir = os.path.join(app_dir, "keys")
    app_private_key_path = os.path.join(keys_dir, "app_private_key.pem")
    alipay_public_key_path = os.path.join(keys_dir, "alipay_public_key.pem")

    # 读取密钥
    with open(app_private_key_path, "r", encoding="utf-8") as f:
        app_private_key = f.read().strip()
    with open(alipay_public_key_path, "r", encoding="utf-8") as f:
        alipay_public_key = f.read().strip()

    # ✅ 创建沙箱客户端
    alipay = AliPay(
        appid="9021000156670869",  # 你的支付宝沙箱 APP ID
        app_notify_url=None,        # 回调 URL 通常在接口调用中传入
        app_private_key_string=app_private_key,
        alipay_public_key_string=alipay_public_key,
        sign_type="RSA2",
        debug=True  # ✅ 启用沙箱模式
    )

    # ✅ 为旧版SDK手动设置沙箱网关地址
    alipay._AliPay__gateway = "https://openapi-sandbox.dl.alipaydev.com/gateway.do"

    return alipay


# AES CBC PKCS7 helper for passback_params
def aes_encrypt(data: str, key: str) -> str:
    """
    data: 原文字符串
    key: 任意字符串(会补/截断为32字节)
    返回 base64(iv + ciphertext)
    """
    key_bytes = key.encode().ljust(32, b"\0")[:32]
    cipher = AES.new(key_bytes, AES.MODE_CBC)
    padded = pad(data.encode("utf-8"), AES.block_size)
    encrypted = cipher.encrypt(padded)
    return base64.b64encode(cipher.iv + encrypted).decode()


def aes_decrypt(data_b64: str, key: str) -> str:
    key_bytes = key.encode().ljust(32, b"\0")[:32]
    raw = base64.b64decode(data_b64)
    iv = raw[:16]
    ct = raw[16:]
    cipher = AES.new(key_bytes, AES.MODE_CBC, iv)
    decrypted = unpad(cipher.decrypt(ct), AES.block_size)
    return decrypted.decode("utf-8")

