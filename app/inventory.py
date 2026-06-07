import os
import json
import random
import calendar
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional
from .database import SessionLocal, config
from .models import (
    Asset, StorageLocation, Employee, InventoryTask, InventoryRecord,
    InventoryDifference, Department
)
from .utils import get_logger, ensure_directories, format_amount, get_period_str
from .operation_log import OperationLogService
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

logger = get_logger('inventory')


class InventoryService:

    @staticmethod
    def generate_task_no() -> str:
        now = datetime.now()
        return f"INV{now.strftime('%Y%m%d%H%M%S')}{random.randint(100, 999)}"

    @staticmethod
    def generate_monthly_inventory_tasks(inventory_month: str = None) -> Dict:
        """每月1号自动生成盘点任务，按区域分派"""
        if inventory_month is None:
            inventory_month = get_period_str(date.today())

        db = SessionLocal()
        tasks_created = 0
        total_assets = 0

        try:
            existing = db.query(InventoryTask).filter(
                InventoryTask.inventory_month == inventory_month
            ).count()
            if existing > 0:
                logger.warning(f"Inventory tasks for {inventory_month} already exist, count={existing}")
                return {'success': True, 'tasks_created': 0, 'message': '当月盘点任务已存在'}

            year, month = map(int, inventory_month.split('-'))
            start_date = date(year, month, 1)
            end_date = date(year, month, calendar.monthrange(year, month)[1])

            locations = db.query(StorageLocation).filter(
                StorageLocation.current_count > 0
            ).all()

            if not locations:
                logger.warning("No storage locations with assets found")
                return {'success': False, 'error': '没有需要盘点的存放区域'}

            employees = db.query(Employee).filter(
                Employee.is_active == True,
                Employee.role.in_(['admin', 'asset_manager', 'employee'])
            ).all()

            employee_idx = 0
            for location in locations:
                try:
                    location_assets = db.query(Asset).filter(
                        Asset.location_id == location.id,
                        Asset.status.notin_(['scrapped', 'scrapping'])
                    ).all()

                    if not location_assets:
                        continue

                    if employees:
                        assignee = employees[employee_idx % len(employees)]
                        employee_idx += 1
                    else:
                        continue

                    task = InventoryTask(
                        task_no=InventoryService.generate_task_no(),
                        task_name=f'{inventory_month}_{location.location_name}_盘点',
                        inventory_month=inventory_month,
                        location_id=location.id,
                        assignee_id=assignee.id,
                        status='pending',
                        total_count=len(location_assets),
                        scanned_count=0,
                        matched_count=0,
                        surplus_count=0,
                        deficit_count=0,
                        start_date=start_date,
                        end_date=end_date
                    )
                    db.add(task)
                    tasks_created += 1
                    total_assets += len(location_assets)

                    OperationLogService.log(
                        operation_type='create_inventory_task',
                        operation_module='inventory',
                        operation_detail=f'生成盘点任务{task.task_no}，区域：{location.location_name}，'
                                         f'资产数：{len(location_assets)}，盘点人：{assignee.emp_name}',
                        db=db
                    )
                except Exception as e:
                    logger.error(f"Failed to create inventory task for location {location.id}: {str(e)}")
                    continue

            db.commit()
            logger.info(f"Inventory tasks generated: {tasks_created} tasks, {total_assets} assets")
            return {
                'success': True,
                'tasks_created': tasks_created,
                'total_assets': total_assets,
                'inventory_month': inventory_month
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Generate inventory tasks failed: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def scan_asset(task_id: str, scanned_code: str, scanner_id: str, actual_location_id: str = None) -> Dict:
        """扫码盘点，自动比对实物与台账"""
        db = SessionLocal()
        try:
            task = db.query(InventoryTask).filter(InventoryTask.id == task_id).first()
            if not task:
                return {'success': False, 'error': '盘点任务不存在'}
            if task.status in ('completed', 'cancelled'):
                return {'success': False, 'error': f'盘点任务状态为{task.status}，不能继续盘点'}

            asset_code = scanned_code
            asset_id = None
            try:
                if scanned_code.startswith('{'):
                    qr_data = json.loads(scanned_code)
                    asset_code = qr_data.get('asset_code', scanned_code)
                    asset_id = qr_data.get('asset_id')
            except:
                pass

            asset = None
            if asset_id:
                asset = db.query(Asset).filter(Asset.id == asset_id).first()
            if not asset:
                asset = db.query(Asset).filter(Asset.asset_code == asset_code).first()

            expected_location_id = task.location_id

            result = 'matched'
            remark = ''

            if asset:
                if asset.status in ('scrapped', 'scrapping'):
                    result = 'scrapped'
                    remark = '资产已报废'
                elif actual_location_id and actual_location_id != expected_location_id:
                    result = 'mismatched'
                    remark = f'位置不符，台账位置ID={expected_location_id}，实际位置ID={actual_location_id}'
                elif asset.location_id != expected_location_id:
                    result = 'mismatched'
                    remark = f'位置不符，台账位置ID={asset.location_id}，任务区域ID={expected_location_id}'

                if result == 'matched':
                    task.matched_count += 1
                elif result == 'mismatched':
                    pass
            else:
                result = 'surplus'
                remark = '系统中无此资产，可能盘盈'
                task.surplus_count += 1

            record = InventoryRecord(
                task_id=task_id,
                asset_id=asset.id if asset else None,
                scanned_code=scanned_code,
                expected_location_id=expected_location_id,
                actual_location_id=actual_location_id or expected_location_id,
                result=result,
                remark=remark,
                scanner_id=scanner_id,
                scan_time=datetime.now()
            )
            db.add(record)
            task.scanned_count += 1

            if result in ('mismatched', 'surplus'):
                diff = InventoryDifference(
                    task_id=task_id,
                    difference_type='surplus' if result == 'surplus' else 'location_mismatch',
                    asset_id=asset.id if asset else None,
                    asset_code=asset.asset_code if asset else asset_code,
                    asset_name=asset.asset_name if asset else '未知资产',
                    expected_location=task.location.location_name if task.location else '',
                    actual_location=actual_location_id or '未知',
                    status='pending'
                )
                db.add(diff)
                task.deficit_count += 0 if result == 'surplus' else 0

            scanned_ids = set(
                r.asset_id for r in db.query(InventoryRecord).filter(
                    InventoryRecord.task_id == task_id,
                    InventoryRecord.asset_id.isnot(None)
                ).all()
            )
            location_assets = db.query(Asset).filter(
                Asset.location_id == task.location_id,
                Asset.status.notin_(['scrapped', 'scrapping'])
            ).all()
            deficit_count = sum(1 for a in location_assets if a.id not in scanned_ids)
            task.deficit_count = deficit_count

            if task.scanned_count >= task.total_count and deficit_count == 0:
                task.status = 'completed'
                task.completed_date = date.today()

            OperationLogService.log(
                operation_type='inventory_scan',
                operation_module='inventory',
                asset_id=asset.id if asset else None,
                asset_code=asset.asset_code if asset else asset_code,
                asset_name=asset.asset_name if asset else None,
                operator_id=scanner_id,
                operation_detail=f'任务{task.task_no}扫码盘点，结果：{result}，{remark}',
                db=db
            )

            db.commit()
            return {
                'success': True,
                'result': result,
                'asset_code': asset_code,
                'asset_name': asset.asset_name if asset else None,
                'remark': remark
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Scan asset error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def finalize_inventory_task(task_id: str) -> Dict:
        """完成盘点任务，生成盘盈盘亏报告"""
        db = SessionLocal()
        try:
            task = db.query(InventoryTask).filter(InventoryTask.id == task_id).first()
            if not task:
                return {'success': False, 'error': '盘点任务不存在'}

            scanned_ids = set(
                r.asset_id for r in db.query(InventoryRecord).filter(
                    InventoryRecord.task_id == task_id,
                    InventoryRecord.asset_id.isnot(None)
                ).all()
            )

            location_assets = db.query(Asset).filter(
                Asset.location_id == task.location_id,
                Asset.status.notin_(['scrapped', 'scrapping'])
            ).all()

            deficit_count = 0
            for asset in location_assets:
                if asset.id not in scanned_ids:
                    existing_diff = db.query(InventoryDifference).filter(
                        InventoryDifference.task_id == task_id,
                        InventoryDifference.asset_id == asset.id,
                        InventoryDifference.difference_type == 'deficit'
                    ).first()
                    if not existing_diff:
                        diff = InventoryDifference(
                            task_id=task_id,
                            difference_type='deficit',
                            asset_id=asset.id,
                            asset_code=asset.asset_code,
                            asset_name=asset.asset_name,
                            expected_location=task.location.location_name if task.location else '',
                            actual_location='未找到',
                            status='pending'
                        )
                        db.add(diff)
                    deficit_count += 1

            task.deficit_count = deficit_count
            task.status = 'completed'
            task.completed_date = date.today()

            OperationLogService.log(
                operation_type='finalize_inventory',
                operation_module='inventory',
                operation_detail=f'完成盘点任务{task.task_no}，盘盈：{task.surplus_count}，盘亏：{task.deficit_count}',
                db=db
            )

            db.commit()
            return {
                'success': True,
                'task_no': task.task_no,
                'matched': task.matched_count,
                'surplus': task.surplus_count,
                'deficit': deficit_count
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Finalize inventory task error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def approve_inventory_difference(
        difference_id: str,
        approver_id: str,
        approved: bool,
        comment: str = None
    ) -> Dict:
        """审批盘点差异"""
        db = SessionLocal()
        try:
            diff = db.query(InventoryDifference).filter(InventoryDifference.id == difference_id).first()
            if not diff:
                return {'success': False, 'error': '差异记录不存在'}
            if diff.status != 'pending':
                return {'success': False, 'error': f'当前状态为{diff.status}，无需审批'}

            if approved:
                diff.status = 'approved'
                diff.approver_id = approver_id
                diff.approve_date = datetime.now()
                diff.approve_comment = comment
            else:
                diff.status = 'rejected'
                diff.approver_id = approver_id
                diff.approve_date = datetime.now()
                diff.approve_comment = comment

            OperationLogService.log(
                operation_type='approve_inventory_diff',
                operation_module='inventory',
                asset_id=diff.asset_id,
                asset_code=diff.asset_code,
                asset_name=diff.asset_name,
                operator_id=approver_id,
                operation_detail=f'盘点差异审批：{"通过" if approved else "拒绝"}，差异类型：{diff.difference_type}',
                db=db
            )

            db.commit()
            return {'success': True, 'status': diff.status}
        except Exception as e:
            db.rollback()
            logger.error(f"Approve inventory difference error: {str(e)}")
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @staticmethod
    def generate_inventory_report(task_id: str, output_path: str = None) -> Optional[str]:
        """生成盘点差异报告"""
        db = SessionLocal()
        try:
            ensure_directories()
            reports_dir = config.get('storage', {}).get('reports_dir', './data/reports')
            if not os.path.isabs(reports_dir):
                reports_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', reports_dir)

            task = db.query(InventoryTask).filter(InventoryTask.id == task_id).first()
            if not task:
                return None

            differences = db.query(InventoryDifference).filter(
                InventoryDifference.task_id == task_id
            ).all()

            if output_path is None:
                output_path = os.path.join(reports_dir, f'盘点报告_{task.task_no}.xlsx')

            wb = Workbook()
            ws = wb.active
            ws.title = '盘点报告'

            ws['A1'] = f'盘点报告 - {task.task_name}'
            ws['A1'].font = Font(bold=True, size=16)
            ws.merge_cells('A1:H1')

            ws['A3'] = '任务编号'
            ws['B3'] = task.task_no
            ws['A4'] = '盘点区域'
            ws['B4'] = task.location.location_name if task.location else ''
            ws['A5'] = '盘点月份'
            ws['B5'] = task.inventory_month
            ws['A6'] = '应盘数量'
            ws['B6'] = task.total_count
            ws['A7'] = '实盘数量'
            ws['B7'] = task.scanned_count
            ws['A8'] = '盘盈数量'
            ws['B8'] = task.surplus_count
            ws['A9'] = '盘亏数量'
            ws['B9'] = task.deficit_count
            ws['A10'] = '完成时间'
            ws['B10'] = str(task.completed_date) if task.completed_date else ''

            headers = ['差异类型', '资产编号', '资产名称', '预期位置', '实际位置', '状态', '审批意见', '创建时间']
            header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
            header_font = Font(bold=True, color='FFFFFF')

            for col_idx, header in enumerate(headers, 1):
                cell = ws.cell(row=12, column=col_idx, value=header)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal='center')

            type_map = {
                'surplus': '盘盈',
                'deficit': '盘亏',
                'location_mismatch': '位置不符'
            }
            status_map = {
                'pending': '待审批',
                'approved': '已通过',
                'rejected': '已拒绝'
            }

            for row_idx, diff in enumerate(differences, 13):
                ws.cell(row=row_idx, column=1, value=type_map.get(diff.difference_type, diff.difference_type))
                ws.cell(row=row_idx, column=2, value=diff.asset_code or '')
                ws.cell(row=row_idx, column=3, value=diff.asset_name or '')
                ws.cell(row=row_idx, column=4, value=diff.expected_location or '')
                ws.cell(row=row_idx, column=5, value=diff.actual_location or '')
                ws.cell(row=row_idx, column=6, value=status_map.get(diff.status, diff.status))
                ws.cell(row=row_idx, column=7, value=diff.approve_comment or '')
                ws.cell(row=row_idx, column=8, value=str(diff.created_at)[:19] if diff.created_at else '')

            for col in range(1, 9):
                ws.column_dimensions[ws.cell(row=12, column=col).column_letter].width = 20

            wb.save(output_path)
            logger.info(f"Inventory report generated: {output_path}")
            return output_path
        except Exception as e:
            logger.error(f"Generate inventory report failed: {str(e)}")
            return None
        finally:
            db.close()
