r"""
初始化实验室与设备演示数据脚本（第 15–17 章辅助脚本）
作用：一键在 MySQL 中建出 labs 与 equipments 表，并写入 3 间真实场景实验室 + 6 台代表性设备
说明：名称与开放时间和后续第 22 章 RAG 知识库文档（计算机/化学/物理实验室）完全对齐，支持幂等重复运行
用法：
    cd D:\projects\my-lab-agent\backend
    .\.venv\Scripts\python.exe init_demo_data.py
"""

import sys

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import AIReceipt, Equipment, Lab, Reservation, User  # noqa: F401


def _guard_non_prod(allow_prod: bool = False) -> None:
    """生产环境默认拒绝自动播种演示实验室与设备数据，防止污染线上库。"""
    env = (settings.APP_ENV or "").strip().lower()
    if env in ("prod", "production") and not allow_prod:
        raise RuntimeError(
            "安全拦截：APP_ENV 为生产环境，拒绝自动写入演示实验室与设备数据！"
            "（如确需在演练环境执行，请显式传入 --allow-prod）。"
        )


def seed_labs_and_equipments(*, allow_prod: bool = False) -> None:
    """自动建表并写入演示实验室与设备（已存在则跳过）。"""
    _guard_non_prod(allow_prod=allow_prod)
    Base.metadata.create_all(bind=engine)

    labs_seed = [
        {
            "name": "计算机实验室",
            "location": "信息楼 A301",
            "capacity": 40,
            "open_time": "08:00",
            "close_time": "21:00",
            "description": "配备高性能 GPU 工作站与深度学习实验环境，适合 AI 算法与软件工程实验。",
            "status": 1,
        },
        {
            "name": "化学实验室",
            "location": "理学楼 B205",
            "capacity": 24,
            "open_time": "08:30",
            "close_time": "18:00",
            "description": "基础有机与分析化学实验空间，进入须穿实验服并佩戴护目镜。",
            "status": 1,
        },
        {
            "name": "物理实验室",
            "location": "实验楼 C102",
            "capacity": 30,
            "open_time": "08:00",
            "close_time": "20:00",
            "description": "光学、电磁学与精密测量综合实验室，配备高精度数字示波器与显微观测仪。",
            "status": 1,
        },
    ]

    equipments_seed = [
        ("计算机实验室", "高性能 GPU 工作站", "RTX 4090 / 64GB RAM", 4, 1, "支持本地大模型推理与深度学习训练"),
        ("计算机实验室", "树莓派物联网套件", "Raspberry Pi 5 8GB", 10, 1, "用于嵌入式与边缘计算课程实验"),
        ("化学实验室", "紫外可见分光光度计", "UV-2600i", 2, 1, "用于溶液吸光度与浓度定量分析"),
        ("化学实验室", "精密分析天平", "万分之一 0.1mg", 5, 1, "使用前需调平并关闭防风罩"),
        ("物理实验室", "电子显微镜", "JSM-7900F", 1, 1, "使用前先检查镜头和样品台，结束后填写使用登记"),
        ("物理实验室", "数字存储示波器", "DSOX1204G 200MHz", 6, 1, "四通道高速波形采集与信号分析"),
    ]

    with SessionLocal() as db:
        lab_map: dict[str, Lab] = {}
        for item in labs_seed:
            lab = db.query(Lab).filter(Lab.name == item["name"]).first()
            if not lab:
                lab = Lab(**item)
                db.add(lab)
                db.flush()  # 立刻拿到自增 id 供下面设备外键引用
                print(f"[新增实验室] {lab.name} (id={lab.id})")
            else:
                print(f"[跳过实验室] {lab.name} 已存在")
            lab_map[lab.name] = lab

        for lab_name, eq_name, spec, qty, status, desc in equipments_seed:
            lab = lab_map[lab_name]
            eq = (
                db.query(Equipment)
                .filter(Equipment.lab_id == lab.id, Equipment.name == eq_name)
                .first()
            )
            if not eq:
                db.add(
                    Equipment(
                        lab_id=lab.id,
                        name=eq_name,
                        spec=spec,
                        quantity=qty,
                        status=status,
                        description=desc,
                    )
                )
                print(f"[新增设备] {lab_name} -> {eq_name}")
            else:
                print(f"[跳过设备] {lab_name} -> {eq_name} 已存在")

        db.commit()
        print("DEMO_DATA_SEEDED_OK")


if __name__ == "__main__":
    seed_labs_and_equipments(allow_prod="--allow-prod" in sys.argv[1:])
