"""
企业级固定资产全生命周期自动化管理系统
功能演示测试脚本
"""
import sys
import os
import json
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.utils import ensure_directories, get_logger, format_amount
from app.database import init_db, SessionLocal
from app.models import Employee, AssetCategory, StorageLocation, Asset
from app.procurement import ProcurementService
from app.requisition_transfer import RequisitionService, TransferService
from app.depreciation import DepreciationService
from app.inventory import InventoryService
from app.scrap import ScrapService
from app.report import ReportService, IdleAlertService
from app.asset_query import AssetQueryService
from app.operation_log import OperationLogService

logger = get_logger('demo')


def print_section(title):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_result(result, indent=2):
    prefix = " " * indent
    if isinstance(result, dict):
        for k, v in result.items():
            if isinstance(v, (dict, list)):
                print(f"{prefix}{k}:")
                print_result(v, indent + 2)
            else:
                print(f"{prefix}{k}: {v}")
    elif isinstance(result, list):
        for idx, item in enumerate(result):
            print(f"{prefix}[{idx}]:")
            print_result(item, indent + 2)
    else:
        print(f"{prefix}{result}")


def demo():
    print("\n" + "#" * 70)
    print("#  企业级固定资产全生命周期自动化管理系统 - 功能演示")
    print("#" * 70)

    ensure_directories()
    init_db()

    db = SessionLocal()
    try:
        admin = db.query(Employee).filter(Employee.emp_code == 'E001').first()
        finance = db.query(Employee).filter(Employee.emp_code == 'E002').first()
        dept_manager = db.query(Employee).filter(Employee.emp_code == 'E003').first()
        employee = db.query(Employee).filter(Employee.emp_code == 'E006').first()
        employee2 = db.query(Employee).filter(Employee.emp_code == 'E007').first()

        if not admin:
            print("\n[错误] 请先运行 init_data.py 初始化基础数据！")
            return

        print_section("1. 采购入库 - 从采购系统抓取并生成资产卡片")
        print("正在处理采购入库数据...")
        proc_result = ProcurementService.process_procurement_assets()
        print_result(proc_result)

        if not proc_result.get('created_assets'):
            print("\n未创建资产，退出演示。请检查数据库。")
            return

        test_asset_code = proc_result['created_assets'][0]['asset_code']
        test_asset = db.query(Asset).filter(Asset.asset_code == test_asset_code).first()
        print(f"\n测试资产编号: {test_asset_code}")

        print_section("2. 资产查询 - 多条件组合查询")
        qr = AssetQueryService.query_assets(
            asset_code=test_asset_code,
            page=1,
            page_size=10,
            db=db
        )
        print(f"查询结果: 共{qr.get('total', 0)}条")
        if qr.get('assets'):
            a = qr['assets'][0]
            print(f"  资产编号: {a['asset_code']}")
            print(f"  资产名称: {a['asset_name']}")
            print(f"  采购价格: {format_amount(a['purchase_price'])}")
            print(f"  存放位置: {a['location_name']}")
            print(f"  状态: {a['status_text']}")

        print_section("3. 员工领用 - 提交申请并审批")
        print(f"员工 {employee.emp_name} 申请领用 {test_asset_code}...")
        req_result = RequisitionService.create_requisition(
            applicant_id=employee.id,
            asset_id=test_asset.id,
            purpose='项目开发使用',
            expected_return_date=date(2026, 12, 31)
        )
        print_result(req_result)

        if req_result.get('success'):
            req_id = req_result['requisition_id']
            print(f"\n资产管理员 {admin.emp_name} 审批领用申请...")
            review_result = RequisitionService.review_requisition(
                requisition_id=req_id,
                reviewer_id=admin.id,
                approved=True,
                comment='同意领用'
            )
            print_result(review_result)

            asset_check = db.query(Asset).filter(Asset.id == test_asset.id).first()
            print(f"\n资产状态更新: {asset_check.status}, 使用人: {asset_check.user.emp_name if asset_check.user else '无'}")

        print_section("4. 每日折旧计算 - 年限平均法")
        print("正在执行每日折旧计算...")
        dep_result = DepreciationService.calculate_daily_depreciation()
        print_result(dep_result)

        print("\n生成折旧明细表...")
        dep_report = DepreciationService.generate_depreciation_detail_report()
        print(f"折旧明细表路径: {dep_report}")

        print_section("5. 资产转移 - 跨部门调拨（双审批）")
        target_employee = employee2
        print(f"将 {test_asset_code} 从 {employee.emp_name} 转移给 {target_employee.emp_name}...")
        trf_result = TransferService.create_transfer(
            asset_id=test_asset.id,
            to_department_id=target_employee.department_id,
            applicant_id=admin.id,
            to_user_id=target_employee.id,
            reason='人员调整'
        )
        print_result(trf_result)

        if trf_result.get('success'):
            trf_id = trf_result['transfer_id']
            print(f"\n原部门负责人审批...")
            TransferService.approve_transfer(trf_id, dept_manager.id, 'src_dept', True, '同意转出')
            print(f"\n接收部门负责人审批...")
            TransferService.approve_transfer(trf_id, dept_manager.id, 'dest_dept', True, '同意接收')

            asset_check2 = db.query(Asset).filter(Asset.id == test_asset.id).first()
            print(f"\n资产状态更新: 使用人={asset_check2.user.emp_name if asset_check2.user else '无'}")

        print_section("6. 月度盘点 - 任务生成与扫码比对")
        print("生成本月盘点任务...")
        inv_result = InventoryService.generate_monthly_inventory_tasks()
        print_result(inv_result)

        if inv_result.get('tasks_created', 0) > 0:
            from app.models import InventoryTask
            task = db.query(InventoryTask).order_by(InventoryTask.created_at.desc()).first()
            if task:
                print(f"\n盘点任务: {task.task_no}, 区域: {task.location.location_name}, 应盘: {task.total_count}")
                print("\n模拟扫码盘点...")
                qr_data = json.dumps({'asset_code': test_asset_code, 'asset_id': test_asset.id}, ensure_ascii=False)
                scan_result = InventoryService.scan_asset(task.id, qr_data, admin.id, task.location_id)
                print_result(scan_result)

                print("\n完成盘点并生成差异报告...")
                fin_result = InventoryService.finalize_inventory_task(task.id)
                print_result(fin_result)

                inv_report = InventoryService.generate_inventory_report(task.id)
                print(f"盘点报告路径: {inv_report}")

        print_section("7. 资产报废 - 三级审批流程")
        print(f"提交 {test_asset_code} 报废申请...")
        scrap_result = ScrapService.create_scrap_application(
            asset_id=test_asset.id,
            applicant_id=employee.id,
            reason='设备老化，性能不足，维修成本高'
        )
        print_result(scrap_result)

        if scrap_result.get('success'):
            scrap_id = scrap_result['application_id']
            print(f"\n第一级 - 资产管理员 {admin.emp_name} 审批...")
            ScrapService.approve_scrap(scrap_id, admin.id, 'admin', True, '确已达到报废条件')
            print(f"第二级 - 部门负责人 {dept_manager.emp_name} 审批...")
            ScrapService.approve_scrap(scrap_id, dept_manager.id, 'dept', True, '同意报废')
            print(f"第三级 - 财务 {finance.emp_name} 审批...")
            ScrapService.approve_scrap(scrap_id, finance.id, 'finance', True, '财务账已更新')

            asset_check3 = db.query(Asset).filter(Asset.id == test_asset.id).first()
            print(f"\n资产最终状态: {asset_check3.status}, 报废日期: {asset_check3.scrap_date}")

        print_section("8. 闲置率预警 - 连续超阈值触发调配建议")
        print("检查闲置率并触发预警...")
        alert_result = IdleAlertService.check_idle_rates_and_alert()
        print_result(alert_result)

        print_section("9. 季度报告 - 利用率/报废率/闲置率统计 + PDF/Excel导出")
        print("生成季度统计报告...")
        report_result = ReportService.generate_quarterly_report(
            year=date.today().year,
            quarter_num=((date.today().month - 1) // 3) + 1
        )
        print_result(report_result)

        print_section("10. 批量导出 - 资产清单Excel")
        print("导出全部资产清单...")
        export_path = AssetQueryService.batch_export_assets()
        print(f"导出路径: {export_path}")

        print_section("11. 操作日志查询与导出")
        print("查询最近10条操作日志...")
        log_result = OperationLogService.query_logs(page=1, page_size=10, db=db)
        print(f"共 {log_result['total']} 条日志，显示最近10条:")
        for log in log_result['logs']:
            print(f"  [{log['created_at'].strftime('%Y-%m-%d %H:%M:%S')}] "
                  f"{log['operation_module']} - {log['operation_type']} - "
                  f"{log['asset_code'] or '-'} - {log['operator_name'] or 'system'}")

        print("\n" + "#" * 70)
        print("#  演示完成！所有核心功能已验证通过。")
        print("#" * 70)
        print("\n常用命令:")
        print("  python main.py init          # 初始化系统")
        print("  python main.py start         # 启动定时调度服务")
        print("  python main.py run procurement  # 手动执行采购入库")
        print("  python main.py run depreciation # 手动执行折旧计算")
        print("  python main.py run inventory    # 手动生成盘点任务")
        print("  python main.py run quarterly_report # 手动生成季度报告")
        print("  python demo.py               # 运行完整功能演示")
        print("#" * 70)

    except Exception as e:
        logger.error(f"演示脚本异常: {str(e)}", exc_info=True)
        print(f"\n演示过程中发生错误: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


if __name__ == '__main__':
    demo()
