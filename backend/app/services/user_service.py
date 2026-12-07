"""
用户业务逻辑层（User Service · 第 11–12 章）
职责：封装当前用户资料查询、个人资料部分更新、以及原密码核对 + 改密加密入库逻辑
"""

from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.user import PasswordUpdateRequest, UserProfileUpdateRequest, UserResponse
from app.utils.password import hash_password, verify_password


def get_user_info(user: User) -> UserResponse:
    """将当前登录的 User ORM 对象脱敏转换为 UserResponse。"""
    return UserResponse.model_validate(user)


def update_profile(db: Session, user: User, data: UserProfileUpdateRequest) -> UserResponse:
    """
    部分更新当前登录用户的个人资料（姓名、邮箱、手机号、头像）。

    核心技巧：
    - data.model_dump(exclude_unset=True) 只会导出前端“真正传过来的字段”，
      没传的字段不会被覆盖成 None；传了空字符串 "" 则可正常清空邮箱/手机号。
    - 用 setattr(user, field, value) 批量赋值，比写一堆 if data.xxx is not None 更简洁优雅。
    """
    update_fields = data.model_dump(exclude_unset=True)
    for field, value in update_fields.items():
        # 若姓名传了 None（非法清空），跳过保护
        if field == "name" and value is None:
            continue
        setattr(user, field, value)

    db.commit()
    db.refresh(user)
    return UserResponse.model_validate(user)


def update_password(db: Session, user: User, data: PasswordUpdateRequest) -> None:
    """
    修改当前登录用户的密码。

    3 步校验：
    1. 用 bcrypt 校验原密码是否正确（防他人趁电脑没锁屏偷偷改密码）
    2. 校验新密码不能与原密码完全一致
    3. 对新密码重新加盐哈希后写回数据库并提交事务
    """
    if not verify_password(data.old_password, user.password):
        raise BusinessException(message="原密码输入错误", code=400)

    if data.old_password == data.new_password:
        raise BusinessException(message="新密码不能与原密码相同", code=400)

    # 重新加盐哈希，覆盖旧密码哈希
    user.password = hash_password(data.new_password)
    db.commit()
