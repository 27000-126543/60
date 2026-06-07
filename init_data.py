"""
系统初始化脚本 - 预置基础数据
包括：部门、员工、资产类别、存放位置等
"""
import sys
import os
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.database import SessionLocal, init_db
from app.models import Department, Employee, AssetCategory, StorageLocation
from app.utils import ensure_directories, get_logger
from app.operation_log import OperationLogService

logger = get_logger('init_data')


def init_basic_data():
    """初始化基础数据"""
    db = SessionLocal()
    try:
        ensure_directories()
        init_db()
        logger.info("开始初始化基础数据...")

        departments_data = [
            {'code': 'D001', 'name': '总经理办公室', 'parent': None, 'role': 'dept_manager'},
            {'code': 'D002', 'name': '技术研发部', 'parent': None, 'role': 'dept_manager'},
            {'code': 'D003', 'name': '市场营销部', 'parent': None, 'role': 'dept_manager'},
            {'code': 'D004', 'name': '财务管理部', 'parent': None, 'role': 'finance'},
            {'code': 'D005', 'name': '人力资源部', 'parent': None, 'role': 'dept_manager'},
            {'code': 'D006', 'name': '行政管理部', 'parent': None, 'role': 'admin'},
            {'code': 'D002-1', 'name': '研发一组', 'parent': 'D002', 'role': 'dept_manager'},
            {'code': 'D002-2', 'name': '研发二组', 'parent': 'D002', 'role': 'dept_manager'},
        ]

        dept_map = {}
        for d_data in departments_data:
            existing = db.query(Department).filter(Department.dept_code == d_data['code']).first()
            if not existing:
                parent_id = None
                if d_data['parent']:
                    parent = db.query(Department).filter(Department.dept_code == d_data['parent']).first()
                    if parent:
                        parent_id = parent.id
                dept = Department(
                    dept_code=d_data['code'],
                    dept_name=d_data['name'],
                    parent_id=parent_id,
                    is_active=True
                )
                db.add(dept)
                dept_map[d_data['code']] = dept
                logger.info(f"创建部门: {d_data['code']} - {d_data['name']}")
            else:
                dept_map[d_data['code']] = existing

        db.flush()

        employees_data = [
            {'code': 'E001', 'name': '张伟', 'dept': 'D006', 'position': '资产管理员', 'role': 'admin'},
            {'code': 'E002', 'name': '李娜', 'dept': 'D004', 'position': '财务主管', 'role': 'finance'},
            {'code': 'E003', 'name': '王强', 'dept': 'D002', 'position': '研发总监', 'role': 'dept_manager'},
            {'code': 'E004', 'name': '刘洋', 'dept': 'D003', 'position': '市场总监', 'role': 'dept_manager'},
            {'code': 'E005', 'name': '陈静', 'dept': 'D006', 'position': '行政总监', 'role': 'dept_manager'},
            {'code': 'E006', 'name': '赵磊', 'dept': 'D002-1', 'position': '高级工程师', 'role': 'employee'},
            {'code': 'E007', 'name': '孙丽', 'dept': 'D002-1', 'position': '中级工程师', 'role': 'employee'},
            {'code': 'E008', 'name': '周涛', 'dept': 'D002-2', 'position': '高级工程师', 'role': 'employee'},
            {'code': 'E009', 'name': '吴敏', 'dept': 'D003', 'position': '市场专员', 'role': 'employee'},
            {'code': 'E010', 'name': '郑浩', 'dept': 'D004', 'position': '会计', 'role': 'employee'},
        ]

        emp_map = {}
        for e_data in employees_data:
            existing = db.query(Employee).filter(Employee.emp_code == e_data['code']).first()
            if not existing:
                dept = dept_map.get(e_data['dept'])
                emp = Employee(
                    emp_code=e_data['code'],
                    emp_name=e_data['name'],
                    department_id=dept.id if dept else None,
                    position=e_data['position'],
                    email=f"{e_data['code'].lower()}@company.com",
                    role=e_data['role'],
                    is_active=True
                )
                db.add(emp)
                emp_map[e_data['code']] = emp
                logger.info(f"创建员工: {e_data['code']} - {e_data['name']}")
            else:
                emp_map[e_data['code']] = existing

        db.flush()

        for d_data in departments_data:
            dept = dept_map.get(d_data['code'])
            if dept and not dept.manager_id:
                if d_data['role'] == 'admin':
                    dept.manager_id = emp_map.get('E001').id if emp_map.get('E001') else None
                elif d_data['role'] == 'finance':
                    dept.manager_id = emp_map.get('E002').id if emp_map.get('E002') else None
                elif d_data['name'] == '技术研发部':
                    dept.manager_id = emp_map.get('E003').id if emp_map.get('E003') else None
                elif d_data['name'] == '市场营销部':
                    dept.manager_id = emp_map.get('E004').id if emp_map.get('E004') else None

        categories_data = [
            {'code': 'IT-HW-PC', 'name': '台式电脑', 'life': 5, 'rate': 0.05},
            {'code': 'IT-HW-LP', 'name': '笔记本电脑', 'life': 5, 'rate': 0.05},
            {'code': 'IT-HW-MN', 'name': '显示器', 'life': 5, 'rate': 0.05},
            {'code': 'IT-HW-PR', 'name': '打印机', 'life': 5, 'rate': 0.05},
            {'code': 'IT-HW-SV', 'name': '服务器', 'life': 5, 'rate': 0.05},
            {'code': 'IT-HW-NW', 'name': '网络设备', 'life': 5, 'rate': 0.05},
            {'code': 'OF-FR-DK', 'name': '办公桌', 'life': 10, 'rate': 0.05},
            {'code': 'OF-FR-CH', 'name': '办公椅', 'life': 5, 'rate': 0.05},
            {'code': 'OF-FR-CB', 'name': '文件柜', 'life': 10, 'rate': 0.05},
            {'code': 'EL-HV-AC', 'name': '空调', 'life': 10, 'rate': 0.05},
            {'code': 'EL-HV-LT', 'name': '灯具', 'life': 5, 'rate': 0.05},
            {'code': 'ME-MC', 'name': '机械设备', 'life': 10, 'rate': 0.05},
        ]

        for c_data in categories_data:
            existing = db.query(AssetCategory).filter(AssetCategory.category_code == c_data['code']).first()
            if not existing:
                cat = AssetCategory(
                    category_code=c_data['code'],
                    category_name=c_data['name'],
                    useful_life_years=c_data['life'],
                    residual_value_rate=c_data['rate']
                )
                db.add(cat)
                logger.info(f"创建资产类别: {c_data['code']} - {c_data['name']}")

        locations_data = [
            {'code': 'LOC-A-1F-001', 'name': 'A栋1层-101机房', 'area': 'A栋', 'building': 'A栋', 'floor': '1层', 'room': '101机房', 'capacity': 200},
            {'code': 'LOC-A-2F-001', 'name': 'A栋2层-研发办公区', 'area': 'A栋', 'building': 'A栋', 'floor': '2层', 'room': '办公区', 'capacity': 500},
            {'code': 'LOC-A-3F-001', 'name': 'A栋3层-研发办公区', 'area': 'A栋', 'building': 'A栋', 'floor': '3层', 'room': '办公区', 'capacity': 500},
            {'code': 'LOC-B-1F-001', 'name': 'B栋1层-市场办公区', 'area': 'B栋', 'building': 'B栋', 'floor': '1层', 'room': '办公区', 'capacity': 300},
            {'code': 'LOC-B-2F-001', 'name': 'B栋2层-行政办公区', 'area': 'B栋', 'building': 'B栋', 'floor': '2层', 'room': '办公区', 'capacity': 200},
            {'code': 'LOC-B-3F-001', 'name': 'B栋3层-财务办公区', 'area': 'B栋', 'building': 'B栋', 'floor': '3层', 'room': '办公区', 'capacity': 100},
            {'code': 'LOC-WH-001', 'name': '中心仓库-A区', 'area': '仓库区', 'building': '仓库', 'floor': '1层', 'room': 'A区', 'capacity': 2000},
            {'code': 'LOC-WH-002', 'name': '中心仓库-B区', 'area': '仓库区', 'building': '仓库', 'floor': '1层', 'room': 'B区', 'capacity': 2000},
        ]

        manager = emp_map.get('E001')
        for l_data in locations_data:
            existing = db.query(StorageLocation).filter(StorageLocation.location_code == l_data['code']).first()
            if not existing:
                loc = StorageLocation(
                    location_code=l_data['code'],
                    location_name=l_data['name'],
                    area=l_data['area'],
                    building=l_data['building'],
                    floor=l_data['floor'],
                    room=l_data['room'],
                    capacity=l_data['capacity'],
                    current_count=0,
                    manager_id=manager.id if manager else None
                )
                db.add(loc)
                logger.info(f"创建存放位置: {l_data['code']} - {l_data['name']}")

        db.commit()
        logger.info("基础数据初始化完成！")

        OperationLogService.log(
            operation_type='system_init',
            operation_module='system',
            operation_detail='系统基础数据初始化完成'
        )

        print("\n" + "=" * 60)
        print("系统初始化完成！")
        print("=" * 60)
        print(f"已创建部门: {len(dept_map)} 个")
        print(f"已创建员工: {len(emp_map)} 人")
        print(f"已创建资产类别: {len(categories_data)} 类")
        print(f"已创建存放位置: {len(locations_data)} 处")
        print("\n默认管理员账号:")
        print("  资产管理员: E001 / 张伟")
        print("  财务审批:   E002 / 李娜")
        print("  研发部门长: E003 / 王强")
        print("  市场部门长: E004 / 刘洋")
        print("=" * 60)

    except Exception as e:
        db.rollback()
        logger.error(f"初始化失败: {str(e)}", exc_info=True)
        raise
    finally:
        db.close()


if __name__ == '__main__':
    init_basic_data()
